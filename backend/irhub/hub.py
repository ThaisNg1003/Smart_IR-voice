"""Bộ điều phối trung tâm: nối CSDL, kênh MQTT, mắt thu IR, học mã, giọng nói và sự kiện."""
import json
import re
import threading
import time

from . import ac_codec, actions, backup
from .db import Database, now_ms
from .events import EventBus
from .captures import Captures
from .learn import LearnManager
from .timers import Timers
from .voice import VoiceService

SLAVE_ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,32}$')


def public_slave(row):
    if not row:
        return None
    return dict(row, online=bool(row['online']))


def _as_int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


class Hub:
    def __init__(self, cfg):
        self.cfg = cfg
        self.started_at = time.time()
        self.db = Database(cfg.DB_PATH)
        self.events = EventBus()
        self.sim_fail_ack = False          # chỉ dùng ở chế độ giả lập
        self._slave_locks = {}
        self._locks_guard = threading.Lock()
        # Trạng thái bộ phát mới nhất trong bộ nhớ: sid → {last_seen, rssi, db_at}. Giảm ghi thẻ nhớ (xem on_slave_status).
        self._live = {}
        self._live_lock = threading.Lock()

        if cfg.SIMULATE:
            from .transport import SimTransport
            from .ir_receiver import SimReceiver
            self.transport = SimTransport(self)
            self.receiver = SimReceiver()
        else:
            from .transport import MqttTransport
            from .ir_receiver import open_receiver
            self.transport = MqttTransport(self)
            try:
                self.receiver = open_receiver(cfg)
                print('[IR] Mắt thu: %s' % self.receiver.device)
            except Exception as e:  # vẫn cho điều khiển được dù mắt thu lỗi
                print('[IR] Mắt thu không hoạt động:', e)
                self.receiver = None

        # Bộ phát ảo pi-local: module IR 360° gắn trên chính Pi
        self.local_tx = None
        if cfg.PI_LOCAL_TX:
            from .ir_sender import open_sender
            try:
                self.local_tx = open_sender(cfg)
                print('[IR] Phát tại Pi: %s' % self.local_tx.device)
            except Exception as e:
                print('[IR] Phát tại Pi không hoạt động:', e)

        self.captures = Captures(self)
        self.learn = LearnManager(self)
        self.timers = Timers(self)
        self.voice = VoiceService(self)

    def start(self):
        if self.cfg.SEED_DEMO:
            from .seed import seed_demo
            seed_demo(self.db)
        # Sau khi khởi động lại, chưa biết bộ phát nào còn sống: chờ status mới
        self.db.run('UPDATE slaves SET online = 0')
        self.register_pi_local()
        self.cleanup_history()
        self.auto_backup()
        self.transport.start()
        threading.Thread(target=self._stale_watch, daemon=True).start()

    # ---------- Bộ phát tại Pi (pi-local) ----------
    def register_pi_local(self):
        """Tạo/cập nhật dòng slaves của bộ phát ảo pi-local. Không có module phát thì đánh dấu mất kết nối."""
        sid, now = self.cfg.PI_LOCAL_ID, now_ms()
        row = self.db.one('SELECT * FROM slaves WHERE id = ?', (sid,))
        online = 1 if self.local_tx and self.local_tx.healthy() else 0
        if not row:
            if not self.local_tx:
                return
            self.db.run("INSERT INTO slaves (id, name, kind, online, fw, last_seen) VALUES (?, ?, 'pi_local', ?, ?, ?)",
                        (sid, 'Bộ phát tại Pi (module 360°)', online, self.cfg.VERSION, now))
        else:
            self.db.run("UPDATE slaves SET kind = 'pi_local', online = ?, fw = ?, last_seen = ? WHERE id = ?",
                        (online, self.cfg.VERSION, now if online else row['last_seen'], sid))
        self.events.publish('slave', public_slave(self.db.one('SELECT * FROM slaves WHERE id = ?', (sid,))))

    # ---------- Bộ phát ESP8266 ----------
    def on_slave_status(self, sid, data):
        """Gọi khi nhận irhub/slave/<id>/status (định kỳ 30 s, retained; LWT = online:false).

        Mỗi lần nhận chỉ cập nhật bộ nhớ (last_seen, rssi). Chỉ ghi CSDL khi bộ phát mới xuất hiện, đổi trạng thái
        hoạt động / IP / firmware, hoặc đã quá SLAVE_DB_REFRESH_S giây kể từ lần ghi trước — đỡ hao thẻ nhớ."""
        if not SLAVE_ID_RE.match(sid or '') or not isinstance(data, dict) or sid == self.cfg.PI_LOCAL_ID:
            return
        online = 1 if data.get('online') else 0
        ip = data.get('ip') if isinstance(data.get('ip'), str) else None
        fw = data.get('fw') if isinstance(data.get('fw'), str) else None
        rssi = _as_int(data.get('rssi'))
        now = now_ms()
        row = self.db.one('SELECT * FROM slaves WHERE id = ?', (sid,))
        live = self._live.get(sid) or {}
        if rssi is None:
            rssi = live.get('rssi')
        changed = not row or bool(row['online']) != bool(online) or bool(ip and ip != row['ip']) or bool(fw and fw != row['fw'])
        due = online and now - live.get('db_at', 0) >= self.cfg.SLAVE_DB_REFRESH_S * 1000
        wrote = False
        if not row:
            self.db.run('INSERT INTO slaves (id, name, online, ip, rssi, fw, last_seen) VALUES (?, ?, ?, ?, ?, ?, ?)',
                        (sid, 'ESP8266 %s' % sid[-4:], online, ip, rssi, fw, now))
            wrote = True
        elif changed or due:
            last_seen = now if online else (live.get('last_seen') or row['last_seen'] or now)
            self.db.run('UPDATE slaves SET online = ?, ip = COALESCE(?, ip), rssi = COALESCE(?, rssi), fw = COALESCE(?, fw), '
                        'last_seen = ? WHERE id = ?', (online, ip, rssi, fw, last_seen, sid))
            wrote = True
        with self._live_lock:
            if online:
                self._live[sid] = {'last_seen': now, 'rssi': rssi, 'db_at': now if wrote else live.get('db_at', 0)}
            else:
                self._live.pop(sid, None)
        if changed or online:
            self.events.publish('slave', self.slave_view(self.db.one('SELECT * FROM slaves WHERE id = ?', (sid,))))

    def slave_view(self, row):
        """Dòng slaves gửi cho giao diện, ghép last_seen / rssi mới nhất trong bộ nhớ."""
        out = public_slave(row)
        if out and out['online']:
            live = self._live.get(out['id'])
            if live:
                out['last_seen'] = live['last_seen']
                if live.get('rssi') is not None:
                    out['rssi'] = live['rssi']
        return out

    def check_stale(self, now=None):
        """Bộ phát quá SLAVE_STALE_S giây không gửi status → mất kết nối (ghi CSDL kèm thời điểm thấy lần cuối)."""
        limit = (now or now_ms()) - self.cfg.SLAVE_STALE_S * 1000
        out = []
        for s in self.db.all("SELECT * FROM slaves WHERE online = 1 AND kind <> 'pi_local'"):
            seen = (self._live.get(s['id']) or {}).get('last_seen') or s['last_seen'] or 0
            if seen < limit:
                with self._live_lock:
                    live = self._live.pop(s['id'], None) or {}
                self.db.run('UPDATE slaves SET online = 0, last_seen = ?, rssi = COALESCE(?, rssi) WHERE id = ?',
                            (seen, live.get('rssi'), s['id']))
                self.events.publish('slave', public_slave(dict(s, online=0, last_seen=seen)))
                out.append(s['id'])
        return out

    def _stale_watch(self):
        """Mỗi 15 giây kiểm tra bộ phát mất kết nối. Mỗi giờ dọn lịch sử cũ và tạo bản sao lưu hằng ngày (nếu chưa có)."""
        last_hourly = time.time()
        while True:
            time.sleep(15)
            try:
                self.timers.tick()
            except Exception as e:
                print('[Hẹn giờ] Lỗi:', e)
            try:
                if time.time() - last_hourly > 3600:
                    last_hourly = time.time()
                    self.cleanup_history()
                    self.auto_backup()
                self.check_stale()
            except Exception as e:      # lỗi CSDL tạm thời không được làm dừng hẳn luồng theo dõi
                print('[Theo dõi] Lỗi:', e)

    # ---------- Sao lưu / khôi phục ----------
    def auto_backup(self):
        try:
            return backup.daily_backup(self.db, self.cfg.BACKUP_KEEP)
        except Exception as e:
            print('[Sao lưu] Không tạo được bản sao lưu:', e)
            return None

    def restore(self, src_path):
        """Khôi phục CSDL rồi làm mới trạng thái bộ phát. Ném backup.BadBackup nếu file không dùng được."""
        safety = backup.restore(self.db, src_path)
        with self._live_lock:
            self._live.clear()
        self.db.run('UPDATE slaves SET online = 0')
        self.transport.resync()      # nhận lại status (retained) của các bộ phát đang chạy
        self.register_pi_local()
        return safety

    def slave_for_device(self, dev):
        """Bộ phát dùng cho thiết bị: bộ được gán riêng (devices.slave_id) nếu có,
        nếu không thì một bộ phát của phòng — ưu tiên bộ đang trực tuyến."""
        if dev.get('slave_id'):
            row = self.db.one('SELECT * FROM slaves WHERE id = ?', (dev['slave_id'],))
            if row:
                return row
        return self.db.one('SELECT * FROM slaves WHERE room_id = ? ORDER BY online DESC, last_seen DESC, id LIMIT 1',
                           (dev['room_id'],))

    # ---------- Lịch sử ----------
    def retention_days(self):
        try:
            return max(0, int(self.db.get_setting('history.retention_days', '90')))
        except (TypeError, ValueError):
            return 90

    def cleanup_history(self):
        """Xoá lịch sử cũ hơn N ngày (0 = giữ mãi)."""
        days = self.retention_days()
        if not days:
            return 0
        _, n = self.db.run('DELETE FROM history WHERE at < ?', (now_ms() - days * 86400000,))
        if n:
            print('[DB] Đã dọn %d dòng lịch sử cũ hơn %d ngày' % (n, days))
        return n

    def log_voice_miss(self, text, source='voice'):
        """Ghi lại câu nói / câu gõ không hiểu để xem lại và thêm từ khoá."""
        entry = {'at': now_ms(), 'device_id': None, 'room_name': None, 'device_name': None, 'key': None, 'label': None,
                 'source': source, 'text': text, 'slave_id': None, 'status': 'not_understood', 'latency_ms': None, 'presses': 0}
        entry['id'], _ = self.db.run('INSERT INTO history (at, source, text, status, presses) VALUES (?, ?, ?, ?, 0)',
                                     (entry['at'], source, text, 'not_understood'))
        self.events.publish('history', entry)
        return entry

    def _slave_lock(self, sid):
        with self._locks_guard:
            return self._slave_locks.setdefault(sid, threading.Lock())

    # ---------- Phát IR ----------
    @staticmethod
    def ir_payload(cmd):
        """Nội dung gửi tới ESP8266 cho một lệnh (dòng commands hoặc kết quả học mã)."""
        if cmd['kind'] == 'protocol':
            return {'type': 'protocol', 'protocol': cmd['protocol'], 'value': cmd['value'], 'bits': cmd['bits']}
        raw = cmd['raw'] if isinstance(cmd['raw'], list) else json.loads(cmd['raw'])
        return {'type': 'raw', 'freq': cmd.get('carrier_khz') or 38, 'data': raw}

    def is_local(self, slave):
        return bool(slave) and (slave.get('kind') == 'pi_local' or slave['id'] == self.cfg.PI_LOCAL_ID)

    def deliver(self, slave, ir):
        """Gửi tới bộ phát và chờ ACK. Trả (status, latency_ms): ok | timeout | offline | error | busy | too_long.
        ESP8266: qua MQTT. pi-local: phát thẳng qua module 360° trên Pi, ACK = nhân Linux đã phát xong."""
        if not slave or not slave['online']:
            return 'offline', None
        local = self.is_local(slave)
        if local and not self.local_tx:
            return 'offline', None
        if not local and ir.get('type') == 'raw' and len(ir.get('data') or []) > self.cfg.ESP_MAX_RAW:
            return 'too_long', None
        lock = self._slave_lock(slave['id'])
        if not lock.acquire(timeout=1.0):   # mỗi bộ phát xử lý một lệnh một lúc
            return 'busy', None
        try:
            t0 = time.monotonic()
            if local:
                ack = self.local_tx.send(ir)
            else:
                ack = self.transport.send(slave['id'], ir, self.cfg.ACK_TIMEOUT_S)
            ms = int((time.monotonic() - t0) * 1000)
        finally:
            lock.release()
        if ack is None:
            return 'timeout', None
        return ('ok', ms) if ack.get('ok') else ('error', None)

    # ---------- Trạng thái ước tính ----------
    def get_state(self, dev):
        row = self.db.one('SELECT * FROM device_state WHERE device_id = ?', (dev['id'],))
        return actions.complete(row, dev['type'])

    def save_state(self, device_id, st):
        cols = actions.STATE_FIELDS
        self.db.run('INSERT OR REPLACE INTO device_state (device_id, %s, updated_at) VALUES (?, %s, ?)'
                    % (', '.join(cols), ', '.join('?' * len(cols))), (device_id,) + tuple(st[c] for c in cols) + (now_ms(),))
        self.events.publish('device_state', {'device_id': device_id, 'state': actions.public(st)})

    def reset_state(self, dev):
        self.save_state(dev['id'], actions.fresh_state(dev['type']))

    def device_keys(self, device_id):
        return {r['key']: r for r in self.db.all('SELECT * FROM commands WHERE device_id = ?', (device_id,))}

    def device_row(self, device_id):
        return self.db.one('SELECT d.*, r.name AS room_name FROM devices d JOIN rooms r ON r.id = d.room_id WHERE d.id = ?',
                           (device_id,))

    # ---------- Phát IR ----------
    def do_action(self, dev, action, value=None, source='web', text=None, power_on=False, slave_id=None, force=False):
        """Một thao tác của giao diện / giọng nói / gõ lệnh trên thiết bị dev (dòng device_row()).
        Ném actions.MissingKey / actions.BadAction. Trả (status, latency_ms, entry, plan)."""
        cmds = self.device_keys(dev['id'])
        if action == 'channel':                     # nút số học bằng nút tự tạo tên "0"…"9"
            for c in list(cmds.values()):
                label = (c.get('label') or '').strip()
                if len(label) == 1 and label in '0123456789':
                    cmds.setdefault('num_' + label, c)
        st = self.get_state(dev)
        if dev['type'] == 'ac':
            modes = self.ac_modes(dev['id'])
            if action == 'mode' and value in actions.MODE_IDS and value not in modes:
                raise actions.BadAction('%s là điều hòa 1 chiều, không có chế độ %s'
                                        % (dev['name'], actions.MODE_LABEL[value]))
            if st.get('mode') not in modes:  # trạng thái cũ mang chế độ máy không có → máy bỏ qua mọi mã sau đó
                st = dict(st, mode=modes[0])
                self.save_state(dev['id'], st)
        tpl = ac_codec.template_for(cmds) if dev['type'] == 'ac' else None
        p = actions.plan_state(st, action, value, power_on, force) if tpl else None
        if p is None:
            p = actions.plan(dev, st, set(cmds), action, value, power_on)
        elif p.steps:                        # điều hòa có giao thức đã biết: dựng một mã mang trạng thái đích
            target = dict(st, **p.steps[0][1])
            cmds = dict(cmds, **{actions.STATE_KEY: {'kind': 'raw', 'raw': tpl.build(target), 'carrier_khz': tpl.khz}})
            p.steps = p.steps * self.cfg.AC_REPEAT     # phát lặp lại cùng một mã trạng thái
        if p.label is None:                  # nút tự học: hiển thị bằng tên nút
            p.label = 'Nút “%s”' % cmds[p.steps[0][0]]['label']
        return self._run(dev, cmds, st, p, source, text, slave_id) + (p,)

    # Điều hòa 1 chiều (chỉ làm mát): mã điều hòa mang CẢ trạng thái, máy 1 chiều nhận gói có chế độ Sưởi thì bỏ qua
    # cả gói (kể cả Bật/Tắt) → với máy đánh dấu 1 chiều, không nhận lệnh Sưởi và không bao giờ phát chế độ Sưởi.
    # Mặc định điều hòa 2 chiều (đủ chế độ). Lưu ở settings 'ac_cool_only.<id>' để khỏi đổi cấu trúc CSDL.
    def cool_only(self, device_id):
        return self.db.get_setting('ac_cool_only.%d' % device_id) == '1'

    def set_cool_only(self, device_id, on):
        if on:
            self.db.set_setting('ac_cool_only.%d' % device_id, '1')
        else:
            self.db.run('DELETE FROM settings WHERE key = ?', ('ac_cool_only.%d' % device_id,))

    def ac_modes(self, device_id):
        return [m for m in actions.MODE_IDS if not (m == 'heat' and self.cool_only(device_id))]

    def state_coded(self, dev):
        """Điều hòa phát mã mang cả trạng thái (phát lại bao nhiêu lần cũng không đổi kết quả)."""
        return dev['type'] == 'ac' and ac_codec.template_for(self.device_keys(dev['id'])) is not None

    def already(self, dev, value):
        """Đừng phát: chỉ có nút Nguồn luân phiên và ước tính đã đúng, phát nữa là thành ngược lại."""
        keys = self.device_keys(dev['id'])
        if ('power_on' if value == 'on' else 'power_off') in keys or self.state_coded(dev):
            return False
        return bool(self.get_state(dev)['power']) == (value == 'on')

    def check_power(self, dev, value):
        """Ném MissingKey ngay lúc đặt hẹn giờ, không đợi tới giờ mới báo."""
        if not self.state_coded(dev):
            actions.plan(dev, self.get_state(dev), set(self.device_keys(dev['id'])), 'power', value)

    def send_command(self, command_id, source='web', text=None, slave_id=None):
        """Phát một nút (lệnh `ir phat`, POST /api/send). Trạng thái ước tính đổi theo nút vừa phát.
        Trả (status, latency_ms, entry) hoặc None nếu không có nút. slave_id: ép qua một bộ phát; None = tự chọn."""
        cmd = self.db.one('SELECT device_id, key, label FROM commands WHERE id = ?', (command_id,))
        if not cmd:
            return None
        dev = self.device_row(cmd['device_id'])
        st = self.get_state(dev)
        p = actions.Plan(cmd['label'], [(cmd['key'], actions.key_effect(cmd['key'], st, dev['type']))])
        return self._run(dev, self.device_keys(dev['id']), st, p, source, text, slave_id)

    def _run(self, dev, cmds, st, p, source, text, slave_id):
        """Phát lần lượt các bước của kế hoạch, dừng ở lần lỗi đầu tiên; ghi MỘT dòng lịch sử cho cả thao tác.
        Trả (status, latency_ms, entry). Không cần phát (đã đúng trạng thái): ('ok', 0, None)."""
        if not p.steps:
            return 'ok', 0, None
        if slave_id:
            slave = self.db.one('SELECT * FROM slaves WHERE id = ?', (slave_id,))
            if not slave:
                return 'no_slave', None, None
        else:
            slave = self.slave_for_device(dev)
            if not slave:
                return 'none', None, None             # phòng chưa có bộ phát nào: không phát, không ghi lịch sử
        status, total, sent = 'ok', 0, []
        for i, (key, patch) in enumerate(p.steps):
            if i:
                time.sleep(self.cfg.ACTION_GAP_MS / 1000.0)      # thiết bị cần nghỉ giữa hai lần bấm
            status, ms = self.deliver(slave, self.ir_payload(cmds[key]))
            if status != 'ok':
                break
            total += ms
            sent.append(key)
            st.update(patch)
        if sent:
            self.save_state(dev['id'], st)
        if status in ('busy', 'too_long') and not sent:
            return status, None, None
        keys = sent + ([p.steps[len(sent)][0]] if status != 'ok' else [])
        entry = {'at': now_ms(), 'device_id': dev['id'], 'room_name': dev['room_name'], 'device_name': dev['name'],
                 'key': ','.join(keys), 'label': p.label, 'source': source, 'text': text,
                 'slave_id': slave['id'] if slave else None, 'status': status if status in ('ok', 'timeout', 'offline') else 'error',
                 'latency_ms': total if status == 'ok' else None, 'presses': len(keys)}
        entry['id'], _ = self.db.run('INSERT INTO history (at, device_id, room_name, device_name, key, label, source, text, slave_id, '
                                     'status, latency_ms, presses) VALUES (:at, :device_id, :room_name, :device_name, :key, :label, '
                                     ':source, :text, :slave_id, :status, :latency_ms, :presses)', entry)
        self.events.publish('history', entry)
        return status, (total if status == 'ok' else None), entry
