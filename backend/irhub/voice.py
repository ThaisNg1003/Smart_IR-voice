"""Giọng nói và gõ lệnh: hiểu một câu tiếng Việt → thiết bị + thao tác (actions.py) → phát IR.

Câu đến từ 2 nơi, cùng một bộ hiểu câu:
  - micro ESP32-S3 → dịch vụ giọng nói (voice_service.py) → MQTT:
        irhub/voice/status {"online": true} (retained, LWT online:false)
        irhub/voice/listening {}  ·  irhub/voice/result {"text": "bật tivi phòng khách"}
  - ô "Gõ lệnh" của giao diện: POST /api/voice/text {text, source}
Pi gửi irhub/voice/config {"enabled": true, "sensitivity": "mid"} (retained). enabled chỉ áp dụng cho micro.

Cách hiểu câu, ba tầng:
  1. Tên nút tự học ("mở netflix", "đảo gió") → đúng nút đó.
  2. Mô hình intent (TF-IDF + LinearSVC, irhub/nlu) + luật nghĩa → thao tác, thông số, thiết bị, hẹn giờ.
  3. Bộ so khớp từ khóa (parse_action) khi mô hình chưa chắc; kết quả phải qua rules.allowed() mới được phát.
Chốt an toàn chạy trước cả ba tầng (kể cả khi VOICE_NLU=0 hay thiếu mô hình): câu hỏi, phủ định, kể lại, có thời gian,
phòng không có trong nhà → không phát ngay. Không chắc thì hỏi lại chứ không đoán.

Câu từ module được xử lý ở một luồng riêng: hàm nhận MQTT phải trả về ngay, nếu không
ACK của ESP8266 (cũng đi qua luồng MQTT đó) không thể tới được trong lúc đang chờ.
"""
import queue
import re
import threading
import time

from . import actions
from .nlu import entities as nlu_entities
from .nlu import model as nlu_model
from .nlu import rules, textnorm
from .nlu.textnorm import fold

TYPE_WORDS = {
    'ac': ['điều hòa', 'máy lạnh', 'máy điều hòa'],
    'tv': ['tivi', 'ti vi', 'tv'],
    'projector': ['máy chiếu', 'projector'],
}
TYPE_NAME = {'ac': 'điều hòa', 'tv': 'tivi', 'projector': 'máy chiếu'}
MSG_NO_DEVICE = 'Không tìm thấy thiết bị trong câu lệnh. Hãy nói kèm tên thiết bị.'
MSG_NO_ACTION = 'Đã nhận ra “%s” nhưng chưa rõ thao tác. Thử “bật”, “tắt”, “tăng”, “giảm”.'
SEND_MSG = {'offline': 'Bộ phát của %s đang mất kết nối', 'timeout': 'Bộ phát không xác nhận lệnh cho %s',
            'error': 'Bộ phát báo lỗi khi phát lệnh cho %s', 'busy': 'Bộ phát của %s đang bận, thử lại sau',
            'too_long': 'Mã của %s quá dài cho ESP8266, hãy phát qua Bộ phát tại Pi', 'no_slave': 'Không tìm thấy bộ phát cho %s',
            'none': 'Phòng của %s chưa có bộ phát IR. Gán bộ phát ở Cài đặt › Bộ phát IR'}
STANDARD_KEYS = set(actions.KEY_LABELS)
INPUT_WORDS = [('hdmi 1', 'HDMI 1'), ('hdmi1', 'HDMI 1'), ('hdmi 2', 'HDMI 2'), ('hdmi2', 'HDMI 2'), ('usb', 'USB'),
               ('vga', 'VGA'), ('truyen hinh', 'TV'), ('nguon vao tv', 'TV'), ('xem tv', 'TV')]
MODE_WORDS = [('hut am', 'dry'), ('kho', 'dry'), ('suoi', 'heat'), ('am', 'heat'), ('quat', 'fan'),
              ('lam mat', 'cool'), ('lanh', 'cool')]
FAN_WORDS = [('tu dong', 'auto'), ('manh', '3'), ('vua', '2'), ('nhe', '1')]
SENSITIVITY = ('low', 'mid', 'high')
LISTEN_ERR = {'no_speech': 'Không nghe thấy gì. Giữ nút trên micro ESP32-S3 trong lúc nói, nói xong mới thả.',
              'error': 'Dịch vụ giọng nói gặp lỗi khi nhận dạng, xem journalctl -u irhub-voice.'}
MSG_NEGATED = 'Câu có ý phủ định nên không phát lệnh nào.'
MSG_TIMER = 'Câu có thời gian nhưng chưa rõ hẹn thế nào nên không phát. Ví dụ: “tắt điều hòa sau 30 phút”.'
MSG_NOT_SURE = 'Chưa chắc ý bạn nên không phát. Hãy nói ngắn gọn hơn, ví dụ “bật điều hòa”, “điều hòa 24 độ”.'
MSG_OFF_NOW = '%s đang tắt theo ước tính nên không phát (phát sẽ giữ máy tắt). Hãy nói “bật %s”, kèm số độ nếu cần.'
# Loại thiết bị mà thao tác dùng được (không nhắc thiết bị mà chỉ có một máy hợp → máy đó)
NEED = {'temp': ('ac',), 'fan': ('ac',), 'mode': ('ac',), 'swing': ('ac', 'other'), 'volume': ('tv', 'projector'),
        'channel': ('tv',), 'input': ('tv', 'projector'), 'mute': ('tv', 'projector'), 'freeze': ('projector',),
        'blank': ('projector',), 'key': ('tv', 'projector'), 'button': ('tv', 'projector')}
NAME_AFTER = r'(?:(?<!\w)(?:%s)|^(?:bat|tat|mo)) (%s)(?!\w)(?! (?:do|phut|gio|tieng|giay|phan|nac|kenh))'
SWING_NAME = re.compile(r'dao gio|swing|canh gio|huong gio|dao canh')
# So trên câu đã fold (không dấu). Phải đứng ngay trước động từ để không bắt nhầm "dừng hình", "bật được không".
NEGATED = re.compile(r'(?<!\w)(dung|khong)( co| nen| tu)? (bat|tat|mo|tang|giam|ha|can|duoc|chuyen|doi|ngat|cat|ngung|nghi'
                     r'|chinh|dat|de|cho|khoi|kich)(?!\w)')
# "giờ" và "gió" cùng thành "gio": "25 gió mạnh" không phải hẹn giờ. "tiếng" chỉ tính khi đi sau một lượng ("tắt tiếng").
TIMED = re.compile(r'(?<!\w)(hen gio|phut|giay|sau \d+|luc \d+|\d+(p|ph|h)|nua (tieng|gio)|(\d+|mot|hai|ba) tieng'
                   r'|\d+ gio(?! (tu dong|manh|vua|nhe|muc|to|lon|cao|thap)))(?!\w)')


def find(phrase, t):
    """Vị trí (đầu, cuối) của cụm từ trong câu đã fold, đúng ranh giới từ; None nếu không có."""
    p = fold(phrase)
    if not p:
        return None
    m = re.search(r'(?<!\w)' + re.escape(p) + r'(?!\w)', t)
    return m.span() if m else None


def key_of(name):
    """Tên phòng / thiết bị / nút về cùng dạng với câu đã chuẩn hóa ("Ti vi" → "tivi")."""
    return fold(textnorm.tidy(name or ''))


def _inside(a, b):
    """Đoạn a nằm gọn trong đoạn b và ngắn hơn b."""
    return b[0] <= a[0] and a[1] <= b[1] and (b[1] - b[0]) > (a[1] - a[0])


def _blank(t, spans):
    for a, b in spans:
        t = t[:a] + ' ' * (b - a) + t[b:]
    return t


class VoiceService:
    def __init__(self, hub):
        self.hub = hub
        self.module_online = bool(hub.cfg.SIMULATE)
        path = getattr(hub.cfg, 'NLU_MODEL', None) or nlu_model.PATH
        self.model = nlu_model.load(path)           # cả khi VOICE_NLU=0: cần để thêm dấu
        if self.model:
            print('[Giọng nói] Đã nạp bộ hiểu câu: %s%s' % (path, '' if hub.cfg.VOICE_NLU else ' (VOICE_NLU=0: chỉ dùng để thêm dấu)'))
        self._jobs = queue.Queue(maxsize=20)
        threading.Thread(target=self._worker, daemon=True).start()

    # ---------- cài đặt ----------
    def settings(self):
        db = self.hub.db
        room = db.get_setting('voice.default_room_id') or ''
        sens = db.get_setting('voice.sensitivity', 'mid')
        return {
            'enabled': db.get_setting('voice.enabled', '1') == '1',
            'sensitivity': sens if sens in SENSITIVITY else 'mid',
            'default_room_id': int(room) if room.isdigit() else None,   # giá trị hỏng không được làm hỏng cả tính năng
        }

    def public(self):
        nlu = 'missing' if not self.model else 'ok' if self.hub.cfg.VOICE_NLU else 'off'
        return dict(self.settings(), module='ok' if self.module_online else 'missing', nlu=nlu)

    def update(self, body):
        db = self.hub.db
        if 'enabled' in body:
            db.set_setting('voice.enabled', '1' if body['enabled'] else '0')
        if body.get('sensitivity') in SENSITIVITY:
            db.set_setting('voice.sensitivity', body['sensitivity'])
        if 'default_room_id' in body:
            db.set_setting('voice.default_room_id', body['default_room_id'] or '')
        self.push_config()

    def push_config(self):
        s = self.settings()
        self.hub.transport.publish('voice/config', {'enabled': s['enabled'], 'sensitivity': s['sensitivity']}, retain=True)

    # ---------- nhận từ module ----------
    def on_message(self, sub, data):
        """Gọi từ luồng MQTT: chỉ ghi nhận rồi trả về ngay."""
        if sub == 'status':
            self.module_online = bool(data.get('online'))
        elif sub == 'listening' and self.settings()['enabled']:
            self.hub.events.publish('voice', {'state': 'listening'})
        elif sub == 'result':
            if not data.get('text'):                   # nghe xong mà không có câu: gỡ "Đang nghe…" trên giao diện
                why = data.get('error') if isinstance(data.get('error'), str) else ''
                self.hub.events.publish('voice', {'state': 'result', 'source': 'voice', 'text': '', 'ok': False,
                                                  'msg': LISTEN_ERR.get(why, LISTEN_ERR['no_speech'])})
                return
            try:
                self._jobs.put_nowait(data.get('text', '') if isinstance(data.get('text'), str) else '')
            except queue.Full:
                print('[Giọng nói] Hàng đợi đầy, bỏ câu:', data.get('text'))

    def _worker(self):
        while True:
            text = self._jobs.get()
            try:
                self.handle_text(text, 'voice', from_module=True)
            except Exception as e:
                print('[Giọng nói] Lỗi khi xử lý "%s": %s' % (text, e))

    def handle_text(self, text, source='voice', from_module=False, client=None, prefer=None):
        """Hiểu câu và phát lệnh (chạy đồng bộ). source: voice | typed. Trả kết quả (cũng gửi lên giao diện
        qua sự kiện "voice"; client = mã tab gửi câu, để tab đó bỏ qua bản sao), hoặc None nếu câu rỗng / module bị tắt.
        prefer = id thiết bị đang mở trên giao diện: được chọn khi câu khớp nhiều thiết bị (vd hai "Điều hòa")."""
        text = (text or '').strip()[:200]
        if not text or (from_module and not self.settings()['enabled']):
            return None
        res = {'state': 'result', 'text': text, 'source': source, 'client': client}
        if from_module:
            # hiện chữ nghe được ngay: phát lặp mã điều hòa mất 2–4 giây, không thì web vẫn "Đang nghe…" suốt lúc đó
            self.hub.events.publish('voice', {'state': 'processing', 'text': text, 'source': source})
        dev, act, msg, m = self.read(text, prefer)
        found = self.entities(m)
        res.update(intent=m.intent, entities=found)
        print('[Giọng nói] %r → %s (chắc chắn: %s, theo: %s, thiết bị: %s, phòng: %s) %s'
              % (text, m.intent or '?', 'có' if m.sure else 'không', m.by or 'từ khóa',
                 dev['type'] if dev else '-', dev['room_name'] if dev else '-', found))
        if dev:
            res.update(device_id=dev['id'], device_name=dev['name'])
        if not act:
            self.hub.log_voice_miss(text, source)
            res.update(ok=False, msg=msg)
        elif act['action'] == 'status':
            res.update(ok=True, msg=self.describe(dev))
        elif act['action'] == 'cancel_timer':
            n = self.hub.timers.cancel(act['value'])
            res.update(ok=True, msg='Đã hủy %d hẹn giờ.' % n if n else 'Không có hẹn giờ nào đang chờ để hủy.')
        elif act['action'] == 'timer':
            try:
                self.hub.check_power(dev, act['value'])
            except actions.MissingKey as e:
                res.update(ok=False, msg='%s chưa học nút “%s”. Vào Cài đặt › Thiết bị để học thêm.' % (dev['name'], e.label))
            else:
                due = self.hub.timers.add(dev, act['value'], act['minutes'], source, text)['due_at']
                word = 'bật' if act['value'] == 'on' else 'tắt'
                res.update(ok=True, msg='Đã hẹn %s %s lúc %s (sau %s). Hủy được ở danh sách hẹn giờ.'
                           % (word, dev['name'], time.strftime('%H:%M', time.localtime(due / 1000.0)), duration(act['minutes'])))
        elif act.get('devices'):
            done = [(d, self._send_all(d, act['value'], source, text)) for d in act['devices']]
            res.update(ok=all(ok for _, (ok, _) in done), msg=' · '.join(msg for _, (_, msg) in done))
        else:
            res.update(self._send(dev, act, source, text))
        self.hub.events.publish('voice', res)
        return res

    def _send_all(self, dev, value, source, text):
        word = 'Bật' if value == 'on' else 'Tắt'
        if self.hub.already(dev, value):
            return True, '%s: đã %s' % (dev['name'], word.lower())
        r = self._send(dev, {'action': 'power', 'value': value}, source, text)
        return r['ok'], '%s: %s' % (dev['name'], word if r['ok'] else r['msg'])

    def _send(self, dev, act, source, text):
        if act.get('relative') and not act.get('power_on') and self.hub.state_coded(dev) and not self.hub.get_state(dev)['power']:
            self.hub.log_voice_miss(text, source)
            return {'ok': False, 'msg': MSG_OFF_NOW % (dev['name'], TYPE_NAME[dev['type']])}
        try:
            status, _, entry, p = self.hub.do_action(dev, act['action'], act.get('value'), source=source, text=text,
                                                     power_on=act.get('power_on', False), force=not act.get('relative'))
        except actions.MissingKey as e:
            return {'ok': False, 'msg': '%s chưa học nút “%s”. Vào Cài đặt › Thiết bị để học thêm.' % (dev['name'], e.label)}
        except actions.BadAction as e:
            return {'ok': False, 'msg': str(e)}
        res = {'label': p.label, 'status': status, 'ok': status == 'ok'}
        if status != 'ok':
            res['msg'] = SEND_MSG.get(status, 'Không phát được lệnh cho %s') % dev['name']
        elif entry is None:
            res['msg'] = '%s đã ở trạng thái “%s”, không cần phát.' % (dev['name'], p.label)
        else:
            res['msg'] = 'Đã phát lệnh IR: %s → %s' % (p.label, dev['name'])
        return res

    def describe(self, dev):
        """Trả lời "điều hòa đang thế nào": trạng thái ước tính + lệnh gần nhất, không phát gì."""
        st = self.hub.get_state(dev)
        parts = ['đang bật' if st['power'] else 'đang tắt']
        if dev['type'] == 'ac':
            parts += ['%d°C' % st['temp'], actions.MODE_LABEL.get(st['mode'], ''),
                      'gió %s' % actions.FAN_LABEL.get(st['fan'], '').lower()]
        elif dev['type'] in ('tv', 'projector'):
            parts += ['âm lượng %d' % st['volume'], 'nguồn %s' % st['input']]
            if dev['type'] == 'tv':
                parts.append('kênh %d' % st['channel'])
        msg = '%s (ước tính, IR không báo ngược): %s.' % (dev['name'], ' · '.join(parts))
        last = self.hub.db.one("SELECT at, label FROM history WHERE device_id = ? AND status = 'ok' ORDER BY at DESC, id DESC LIMIT 1",
                               (dev['id'],))
        if last and last['label']:
            msg += ' Lệnh gần nhất: %s lúc %s.' % (last['label'], time.strftime('%H:%M %d/%m', time.localtime(last['at'] / 1000.0)))
        return msg

    # ---------- hiểu câu ----------
    @staticmethod
    def entities(m):
        """{device, location, param, value} theo bộ regex nlu/entity_extractor.py (mã như CSV: AC, phòng_khách…).
        Chỉ để ghi log / trả API / hiện giao diện, không dùng để chọn lệnh; lỗi thì trả {} chứ không làm hỏng lệnh."""
        try:
            return nlu_entities.extract_entities(m.text, m.intent)
        except Exception as e:           # noqa: BLE001 — regex của bên ngoài, không được làm hỏng đường điều khiển
            print('[Giọng nói] Lỗi bóc tách thực thể: %r' % e)
            return {}

    def understand(self, text, prefer=None):
        """Trả (thiết bị, thao tác, thông báo lỗi). Thao tác = {action, value, power_on?…}. Không phát gì."""
        return self.read(text, prefer)[:3]

    def read(self, text, prefer=None):
        """Như understand() kèm Meaning (intent, độ chắc chắn) để ghi log và đánh giá."""
        db = self.hub.db
        rooms = db.all('SELECT * FROM rooms')
        devices = db.all('SELECT d.*, r.name AS room_name FROM devices d JOIN rooms r ON r.id = d.room_id ORDER BY d.id')
        m = rules.analyse(text, self.model, [r['name'] for r in rooms], [(d['name'], d['type']) for d in devices],
                          predict=self.hub.cfg.VOICE_NLU)
        dev, act, msg = self._decide(text, m, rooms, devices, prefer)
        return dev, act, msg, m

    def _decide(self, text, m, rooms, devices, prefer):
        t = fold(m.full)
        intent = m.intent
        if m.by == 'an toàn' and intent in ('NEGATED', 'STATEMENT', 'LATER'):
            return None, None, m.msg
        guarded = intent in ('CANCEL_TIMER', 'CHECK_STATUS') and m.by == 'an toàn'
        if not guarded and not textnorm.has_accent(text) and NEGATED.search(fold(m.s)):
            return None, None, MSG_NEGATED      # câu không dấu: "dung tat" có thể được thêm dấu sai

        hits = self._button_hits(devices, t)
        own_timer = any(TIMED.search(key_of(c['label'])) for _, c in hits)      # nút tự học tên "Hẹn giờ"
        timer = intent == 'SET_TIMER' and m.by == 'an toàn'
        if hits and not guarded and not (timer and (m.minutes or not own_timer)):
            if m.unknown_room:
                return None, None, 'Chưa có %s trong hệ thống nên không phát.' % m.unknown_room
            if TIMED.search(t) and not own_timer:
                return None, None, MSG_TIMER
            return self._match(m, t, rooms, devices, prefer)        # tầng 1: tên nút tự học

        if m.unknown_room:
            return None, None, 'Chưa có %s trong hệ thống nên không phát.' % m.unknown_room
        if timer and m.msg:
            return None, None, m.msg
        if not guarded and not timer and TIMED.search(fold(m.s)):
            return None, None, MSG_TIMER        # còn thời gian mà không thành hẹn giờ: phát ngay là sai

        room, room_span = self._room(rooms, t)
        cands = self._candidates(devices, t)
        if guarded and intent == 'CANCEL_TIMER':
            return self._cancel(m, room, cands, devices, prefer)
        if 'light' in m.types and not any('den' in key_of(d['name']).split() for d, _ in cands):
            return None, None, rules.MSG['light']
        kinds = m.types - {'light'}
        if len(kinds) > 1:
            return None, None, rules.MSG['multi']
        if kinds and not any(d['type'] in kinds or d['type'] == 'other' for d, _ in cands):
            return None, None, 'Chưa có %s trong hệ thống.' % TYPE_NAME[next(iter(kinds))]
        if cands and all(d['type'] == 'other' for d, _ in cands) and not (guarded or timer):
            return self._match(m, t, rooms, devices, prefer)        # thiết bị IR khác chỉ có nguồn + nút tự học

        a = rules.action(m)
        if a is None:
            return self._match(m, t, rooms, devices, prefer)        # tầng 3
        if 'msg' in a:
            return None, None, a['msg']
        return self._resolve(m, a, room, cands, devices, prefer)    # tầng 2

    def _resolve(self, m, a, room, cands, devices, prefer):
        kind, need = a['action'], NEED.get(a['action'])
        if kind == 'power' and a.get('all'):
            if not cands and a['value'] == 'off' and a.get('every'):
                cands = [(d, None) for d in devices]
            if room:
                here = [c for c in cands if c[0]['room_id'] == room['id']]
                if cands and not here:
                    return None, None, self._pick(cands, room, None, '')[1]
                cands = here
            if not cands:
                return None, None, MSG_NO_DEVICE
            if len(cands) > 1:
                return cands[0][0], dict(action='power', value=a['value'], devices=[d for d, _ in cands]), None
        if not cands:
            if kind in ('power', 'timer'):
                return None, None, MSG_NO_DEVICE
            if kind == 'status':
                need = ('ac',) if rules.TEMP.search(m.body) else ('tv', 'projector') if rules.VOLUME.search(m.body) else None
                if not need:
                    return None, None, MSG_NO_DEVICE
            cands = [(d, None) for d in devices if not need or d['type'] in need]
            if not cands:
                names = ' / '.join(TYPE_NAME[x] for x in need or () if x in TYPE_NAME)
                return None, None, 'Chưa có %s trong hệ thống.' % names if names else MSG_NO_DEVICE
        elif need:
            usable = [c for c in cands if c[0]['type'] in need]
            if not usable:
                return None, None, 'Thao tác này không dùng cho %s.' % cands[0][0]['name']
            cands = usable
        dev, msg = self._pick(cands, room, prefer, fold(m.full))
        if not dev:
            return None, None, msg

        act = {k: v for k, v in a.items() if k not in ('step', 'all', 'every')}
        st = self.hub.get_state(dev)
        step = a.get('step')
        if kind == 'temp' and step:
            act.update(value=(st['temp'] or actions.TEMP_DEFAULT) + step, relative=True)
        elif kind == 'fan' and step:
            levels, cur = ('1', '2', '3'), st['fan']
            if cur in levels:
                v = levels[max(0, min(2, levels.index(cur) + step))]
            else:
                v = '3' if step > 0 else '1'            # đang tự động
            act.update(value=v, relative=True)
        elif kind == 'volume' and step:
            cur = st['volume'] or 0
            v = max(0, min(100, cur + step))
            # ước tính đã chạm đầu thang: vẫn bấm một nấc, vì mức thật có thể khác
            act = {'action': 'volume', 'value': v} if v != cur else {'action': 'key', 'value': 'vol_up' if step > 0 else 'vol_down'}
        elif kind == 'channel' and step:
            cur = st['channel'] or 1
            act = {'action': 'channel', 'value': cur + step} if cur + step >= 1 else {'action': 'key', 'value': 'ch_down'}
        elif kind == 'mute' and dev['type'] == 'projector':
            act = {'action': 'key', 'value': 'mute'}
        elif kind == 'input' and a['value'] not in actions.INPUTS[dev['type']]:
            return None, None, rules.MSG['input']
        elif kind == 'button':
            wanted = [key_of(n) for n in a['names']]
            btn = next((c for c in self._custom(dev['id']) if key_of(c['label']) in wanted), None)
            if not btn:
                return None, None, '%s chưa học nút “%s”. Vào Cài đặt › Thiết bị để học thêm.' % (dev['name'], a['names'][0].capitalize())
            act = {'action': 'key', 'value': btn['key']}
        elif kind == 'swing':
            btn = next((c for c in self._custom(dev['id']) if c['key'] == 'swing' or SWING_NAME.search(key_of(c['label']))), None)
            if not btn:
                return None, None, '%s chưa học nút “Đảo gió”. Vào Cài đặt › Thiết bị để học thêm.' % dev['name']
            act = {'action': 'key', 'value': btn['key']}
        return dev, act, None

    def _cancel(self, m, room, cands, devices, prefer):
        pending = self.hub.timers.list()
        if m.types and not cands:
            return None, None, 'Chưa có %s trong hệ thống.' % ' / '.join(TYPE_NAME.get(x, 'đèn') for x in sorted(m.types))
        dev = None
        if cands:
            dev, msg = self._pick(cands, room, prefer, fold(m.full))
            if not dev:
                return None, None, msg
            pending = [x for x in pending if x['device_id'] == dev['id']]
        else:
            if room:
                ids = {d['id'] for d in devices if d['room_id'] == room['id']}
                pending = [x for x in pending if x['device_id'] in ids]
            if len(pending) > 1 and not rules.ALL.search(m.body):
                return None, None, 'Có %d hẹn giờ đang chờ. Hãy nói tên thiết bị, hoặc “hủy tất cả hẹn giờ”.' % len(pending)
        return dev, {'action': 'cancel_timer', 'value': [x['id'] for x in pending]}, None

    @staticmethod
    def _room(rooms, t):
        room, span = None, None
        for r in rooms:
            sp = find(key_of(r['name']), t)
            if sp and (not span or sp[1] - sp[0] > span[1] - span[0]):
                room, span = r, sp
        return room, span

    @staticmethod
    def _name_span(dev, t):
        name = key_of(dev['name'])
        if not name.isdigit():
            return find(name, t)
        # tên chỉ là số ("1") chỉ tính khi đứng sau tên ĐÚNG loại của nó hoặc sau động từ đầu câu:
        # không phải số trong "kênh 1", "giảm 1 độ", và "tắt tivi 1" không phải điều hòa tên "1"
        before = [key_of(w) for w in TYPE_WORDS.get(dev['type'], [])] + ['thiet bi', 'may']
        hit = re.search(NAME_AFTER % ('|'.join(before), re.escape(name)), t)
        return hit.span(1) if hit else None

    def _candidates(self, devices, t):
        out = []
        for d in devices:
            words = TYPE_WORDS.get(d['type'])
            if not words:
                first = key_of(d['name']).split()[:1]       # thiết bị IR khác: "quạt", "loa", "đèn"…
                words = [w for w in first if not w.isdigit()]
            spans = [sp for sp in [self._name_span(d, t)] + [find(key_of(w), t) for w in words] if sp]
            if spans:
                out.append((d, max(spans, key=lambda sp: sp[1] - sp[0])))
        return [c for c in out if not any(_inside(c[1], o[1]) for o in out)]

    def _pick(self, cands, room, prefer, t):
        """Chọn một thiết bị trong các thiết bị khớp. Trả (thiết bị, None) hoặc (None, câu hỏi lại)."""
        if room:
            names = ', '.join(sorted({TYPE_NAME.get(c[0]['type'], c[0]['name']) for c in cands}))
            cands = [c for c in cands if c[0]['room_id'] == room['id']]
            if not cands:
                return None, '%s không có %s.' % (room['name'], names.lower())
        if len(cands) > 1 and prefer:
            cands = [c for c in cands if c[0]['id'] == prefer] or cands
        if len(cands) > 1:
            default = self.settings()['default_room_id']
            cands = [c for c in cands if c[0]['room_id'] == default] or cands
        if len(cands) > 1:     # chỉ một thiết bị có nút tự học được nhắc tới ("quạt đảo gió") → chọn nó
            own = [c for c in cands if self._button_hits([c[0]], t)]
            cands = own if len(own) == 1 else cands
        if len(cands) > 1:
            names = ', '.join('%s (%s)' % (c[0]['name'], c[0]['room_name']) for c in cands[:4])
            same_room = len({c[0]['room_id'] for c in cands}) == 1
            return None, 'Có %d thiết bị khớp: %s. Hãy nói %s.' % (
                len(cands), names, 'đầy đủ tên thiết bị' if same_room else 'kèm tên phòng')
        return cands[0][0], None

    def _button_hits(self, devices, t):
        out = []
        for d in devices:
            for c in self._custom(d['id']):
                label = key_of(c['label'])
                if find('nut ' + label if label.isdigit() else label, t):
                    out.append((d, c))
        return out

    def _match(self, m, t, rooms, devices, prefer):
        """Tầng 1 và 3: tên nút tự học, bộ so khớp từ khóa."""
        room, room_span = self._room(rooms, t)
        cands = self._candidates(devices, t)
        if not cands:
            # Không nhắc tên thiết bị: thử tên nút tự học ("đảo gió") trên mọi thiết bị
            hits = self._button_hits([d for d in devices if not room or d['room_id'] == room['id']], t)
            if len({d['id'] for d, _ in hits}) == 1:
                d, c = max(hits, key=lambda h: len(h[1]['label']))
                return d, {'action': 'key', 'value': c['key']}, None
            return None, None, MSG_NO_DEVICE
        dev, msg = self._pick(cands, room, prefer, t)
        if not dev:
            return None, None, msg
        own = self._button_hits([dev], t)
        if own:
            return dev, {'action': 'key', 'value': max(own, key=lambda h: len(h[1]['label']))[1]['key']}, None
        span = next(sp for d, sp in cands if d['id'] == dev['id'])
        spans = [sp for sp in (room_span, span, self._name_span(dev, t)) if sp]
        rest = _blank(t, spans)
        if re.search(r'\btất cả\b', m.s):
            rest = re.sub(r'(?<!\w)tat ca(?!\w)', '      ', rest)       # bỏ dấu thì "tất" trùng "tắt"
        act = self.parse_action(dev, rest)
        if not act:
            return dev, None, MSG_NO_ACTION % dev['name']
        called = [dev['name']] + (dev['name'].split()[:1] if dev['type'] == 'other' else [])     # "quạt" = Quạt điều hòa
        if not rules.allowed(m, act, called):
            return dev, None, MSG_NOT_SURE
        if act['action'] in ('temp', 'volume'):
            a = rules.measure(m, act['action'])
            if not a:
                return dev, None, MSG_NOT_SURE
            return self._resolve(m, a, None, [(dev, span)], devices, None)
        return dev, act, None

    def _custom(self, device_id):
        return [c for c in self.hub.db.all('SELECT key, label FROM commands WHERE device_id = ?', (device_id,))
                if c['key'] not in STANDARD_KEYS]

    def parse_action(self, dev, rest):
        """Bộ so khớp từ khóa trên phần câu còn lại (đã bỏ tên phòng/thiết bị, đã fold). None nếu không rõ."""
        t = dev['type']
        st = self.hub.get_state(dev)

        def has(*phrases):
            return any(find(ph, rest) for ph in phrases)
        nums = [int(n) for n in re.findall(r'(?<!\w)(\d{1,4})(?!\w)', rest)]

        if t == 'tv' and has('tat tieng', 'im lang'):
            return {'action': 'mute', 'value': True}
        if t == 'tv' and has('bat tieng', 'mo tieng'):
            return {'action': 'mute', 'value': False}
        if t == 'projector':
            if has('bo dung hinh', 'tiep tuc'):
                return {'action': 'freeze', 'value': False}
            if has('dung hinh'):
                return {'action': 'freeze', 'value': True}
            if has('hien hinh', 'bat hinh', 'mo hinh'):
                return {'action': 'blank', 'value': False}
            if has('tat hinh'):
                return {'action': 'blank', 'value': True}
        if t in actions.INPUTS:
            for word, name in INPUT_WORDS:
                if find(word, rest) and name in actions.INPUTS[t]:
                    return {'action': 'input', 'value': name}
            if has('nguon vao', 'chuyen nguon'):
                return {'action': 'key', 'value': 'source'}
        if has('tat'):
            return {'action': 'power', 'value': 'off'}
        on_word = has('bat', 'mo')
        if t == 'ac':
            if nums and (has('do', 'nhiet do') or len(nums) == 1):
                n = nums[0]
                if actions.TEMP_MIN <= n <= actions.TEMP_MAX:          # mức cần đặt: "24 độ", "giảm xuống 24"
                    return {'action': 'temp', 'value': n, 'power_on': True}
                sign = 1 if has('tang', 'them', 'nong len', 'am len') else -1 if has('giam', 'bot', 'ha', 'mat hon', 'lanh hon') else 0
                if sign and n < actions.TEMP_MIN and not has('gio', 'toc do'):      # mức thay đổi: "giảm 1 độ"
                    return {'action': 'temp', 'value': (st['temp'] or actions.TEMP_DEFAULT) + sign * n, 'power_on': on_word,
                            'relative': True}
                return None                    # "45 độ", "gió 2": không kẹp thành 30 / 16 rồi phát bừa
            if has('gio', 'toc do'):
                for word, fid in FAN_WORDS:
                    if find(word, rest):
                        return {'action': 'fan', 'value': fid, 'power_on': True}
            for word, mid in MODE_WORDS:
                if find(word, rest) and (word in ('hut am', 'suoi', 'lam mat') or has('che do')):
                    return {'action': 'mode', 'value': mid, 'power_on': True}
            if has('che do'):
                return None                    # "chế độ ngủ", "chế độ turbo": không đổi bừa thành Làm mát
            if has('tang', 'nong len', 'am len'):
                return {'action': 'temp', 'value': (st['temp'] or actions.TEMP_DEFAULT) + 1, 'relative': True}
            if has('giam', 'mat hon', 'lanh hon'):
                return {'action': 'temp', 'value': (st['temp'] or actions.TEMP_DEFAULT) - 1, 'relative': True}
        if t == 'tv' and has('kenh'):
            if nums:
                return {'action': 'channel', 'value': nums[0]}
            if has('tiep', 'sau', 'len', 'tang'):
                return {'action': 'channel', 'value': (st['channel'] or 1) + 1}
            if has('truoc', 'xuong', 'giam', 'lui'):
                return {'action': 'channel', 'value': max(1, (st['channel'] or 1) - 1)}
        if t in ('tv', 'projector'):
            if has('am luong') and nums:
                return {'action': 'volume', 'value': nums[0]}
            if has('tang', 'to len', 'to hon', 'lon'):
                return {'action': 'volume', 'value': min(100, (st['volume'] or 0) + rules.REL_VOLUME)}
            if has('giam', 'nho', 'be'):
                return {'action': 'volume', 'value': max(0, (st['volume'] or 0) - rules.REL_VOLUME)}
        if on_word:
            return {'action': 'power', 'value': 'on'}
        return None


def duration(minutes):
    h, mi = divmod(minutes, 60)
    return ' '.join(p for p in ('%d giờ' % h if h else '', '%d phút' % mi if mi else '') if p)
