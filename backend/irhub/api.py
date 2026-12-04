"""REST API cho giao diện Web. Danh sách đầy đủ: docs/api.md."""
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time

from flask import Blueprint, Response, after_this_request, current_app, jsonify, request, send_file

from . import ac_codec, actions, backup as backups
from .db import now_ms
from .learn import ReceiverBusy

bp = Blueprint('api', __name__, url_prefix='/api')
KEY_RE = re.compile(r'^[a-z0-9_]{1,20}$')


def hub():
    return current_app.extensions['irhub']


def auth():
    return current_app.extensions['irhub_auth']


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def err(status, code, message):
    return jsonify(error=code, message=message), status


def body():
    return request.get_json(silent=True) or {}


def ci_taken(rows, field, value, skip_id=None):
    """So trùng không phân biệt hoa thường, đúng cả chữ có dấu (NOCASE của SQLite chỉ xử lý A–Z)."""
    v = value.casefold()
    return any(r[field].casefold() == v and r['id'] != skip_id for r in rows)


def text(v, lo, hi):
    v = (v or '').strip() if isinstance(v, str) else ''
    return v if lo <= len(v) <= hi else None


# Báo cho các trình duyệt khác đang mở rằng dữ liệu vừa đổi (thêm phòng, sửa thiết bị…) để chúng tự tải lại.
# Gửi lệnh, thao tác thiết bị, gõ lệnh, đăng nhập, học mã (trừ lúc lưu) không làm đổi cấu hình nên không báo
# (trạng thái thiết bị và lịch sử đã có sự kiện riêng: device_state, history).
QUIET_PREFIXES = ('/api/send', '/api/login', '/api/logout', '/api/dev/', '/api/captures/listen', '/api/voice/text', '/api/timers')


@bp.after_request
def _notify_change(resp):
    p = request.path
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE') and resp.status_code < 400 and not p.startswith(QUIET_PREFIXES) \
            and not p.endswith(('/action', '/state', '/identify')) and not (p.startswith('/api/learn') and not p.endswith('/save')) \
            and not (p.startswith('/api/captures/') and p.endswith('/test')):
        hub().events.publish('changed', {'path': p, 'client': request.headers.get('X-Client-Id')})
    return resp


@bp.errorhandler(sqlite3.IntegrityError)
def _integrity(e):
    return err(409, 'conflict', 'Dữ liệu bị trùng hoặc đang được dùng')


# ---------- Đăng nhập (PIN) ----------
@bp.get('/auth')
def auth_status():
    return jsonify(auth().status())


@bp.post('/login')
def login():
    ok, e = auth().login(body().get('pin'))
    return jsonify(auth().status()) if ok else err(*e)


@bp.post('/logout')
def logout():
    auth().logout()
    return jsonify(auth().status())


# ---------- Hệ thống ----------
@bp.get('/system')
def system():
    h = hub()
    try:
        with open('/proc/uptime') as f:
            uptime = int(float(f.read().split()[0]))
    except OSError:
        uptime = int(time.time() - h.started_at)
    try:
        with open('/sys/class/thermal/thermal_zone0/temp') as f:
            cpu = round(int(f.read()) / 1000.0, 1)
    except (OSError, ValueError):
        cpu = None
    du = shutil.disk_usage(os.path.dirname(os.path.abspath(h.cfg.DB_PATH)))
    return jsonify(uptime_s=uptime, cpu_temp_c=cpu, disk_used_mb=du.used // 2**20, disk_total_mb=du.total // 2**20,
                   db_size_kb=h.db.size_bytes() // 1024, db_schema=h.db.version, mqtt='ok' if h.transport.healthy() else 'error',
                   ir_receiver='ok' if h.receiver and h.receiver.healthy() else 'error', version=h.cfg.VERSION, simulate=h.cfg.SIMULATE,
                   ir_backend='sim' if h.cfg.SIMULATE else 'lirc',
                   ir_rx_device=getattr(h.receiver, 'device', None) if h.receiver else None,
                   pi_local=('ok' if h.local_tx.healthy() else 'error') if h.local_tx else ('error' if h.cfg.PI_LOCAL_TX else 'off'),
                   pi_local_device=getattr(h.local_tx, 'device', None) if h.local_tx else None,
                   voice_module='ok' if h.voice.module_online else 'missing',
                   captures_new=h.captures.counts().get('moi', 0))


@bp.get('/backup')
def backup():
    fd, path = tempfile.mkstemp(suffix='.db')
    os.close(fd)
    hub().db.backup_to(path)

    @after_this_request
    def _cleanup(resp):
        try:
            os.remove(path)
        except OSError:
            pass
        return resp
    return send_file(path, as_attachment=True, download_name=time.strftime('irhub-backup-%Y%m%d-%H%M.db'))


@bp.get('/backups')
def backups_list():
    """Bản sao lưu tự động hằng ngày và bản sao an toàn tạo trước mỗi lần khôi phục."""
    return jsonify(keep=hub().cfg.BACKUP_KEEP, items=backups.list_backups(hub().cfg.DB_PATH))


@bp.get('/backups/<name>')
def backups_download(name):
    p = backups.backup_path(hub().cfg.DB_PATH, name)
    if not p:
        return err(404, 'not_found', 'Không có bản sao lưu này')
    return send_file(p, as_attachment=True, download_name=name)


@bp.post('/restore')
def restore():
    """Khôi phục từ file tải lên (multipart, trường "file") hoặc từ bản sao lưu trên Pi ({"name": "..."})."""
    h = hub()
    up = request.files.get('file')
    tmp = None
    try:
        if up:
            fd, tmp = tempfile.mkstemp(suffix='.db', dir=os.path.dirname(os.path.abspath(h.cfg.DB_PATH)))
            os.close(fd)
            up.save(tmp)
            src = tmp
        else:
            src = backups.backup_path(h.cfg.DB_PATH, body().get('name'))
            if not src:
                return err(404, 'not_found', 'Không có bản sao lưu này')
        safety = h.restore(src)
    except backups.BadBackup as e:
        return err(400, 'bad_backup', str(e))
    finally:
        if tmp and os.path.exists(tmp):
            os.remove(tmp)
    return jsonify(ok=True, safety_backup=safety)


@bp.get('/events')
def events():
    return Response(hub().events.stream(), mimetype='text/event-stream',
                    headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


# ---------- Cài đặt chung ----------
@bp.get('/settings')
def settings_get():
    return jsonify(history_retention_days=hub().retention_days())


@bp.patch('/settings')
def settings_set():
    b = body()
    if 'history_retention_days' in b:
        v = b['history_retention_days']
        if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 3650:
            return err(400, 'retention', 'Số ngày lưu lịch sử từ 0 (giữ mãi) đến 3650')
        hub().db.set_setting('history.retention_days', str(v))
        hub().cleanup_history()
    return settings_get()


# ---------- Loại thiết bị, danh mục điều khiển ----------
@bp.get('/device-types')
def device_types():
    return jsonify(hub().db.all('SELECT code, label FROM device_types ORDER BY sort_order, label'))


@bp.get('/controls')
def controls():
    """Chế độ, tốc độ gió, nguồn vào, nút cần học khi thêm thiết bị, tên nút chuẩn (actions.py)."""
    return jsonify(actions.controls())


# ---------- Phòng ----------
@bp.get('/rooms')
def rooms_list():
    return jsonify(hub().db.all("SELECT r.id, r.name FROM rooms r LEFT JOIN ui_order o ON o.kind = 'room' AND o.item_id = r.id "
                                'ORDER BY o.pos IS NULL, o.pos, r.id'))


@bp.post('/rooms')
def rooms_create():
    name = text(body().get('name'), 1, 24)
    if not name:
        return err(400, 'name', 'Tên phòng từ 1 đến 24 ký tự')
    db = hub().db
    if ci_taken(db.all('SELECT id, name FROM rooms'), 'name', name):
        return err(409, 'exists', 'Đã có phòng tên này')
    rid, _ = db.run('INSERT INTO rooms (name, created_at) VALUES (?, ?)', (name, now_ms()))
    return jsonify(id=rid, name=name), 201


@bp.patch('/rooms/<int:rid>')
def rooms_update(rid):
    name = text(body().get('name'), 1, 24)
    if not name:
        return err(400, 'name', 'Tên phòng từ 1 đến 24 ký tự')
    db = hub().db
    if ci_taken(db.all('SELECT id, name FROM rooms'), 'name', name, rid):
        return err(409, 'exists', 'Đã có phòng tên này')
    _, n = db.run('UPDATE rooms SET name = ? WHERE id = ?', (name, rid))
    return jsonify(id=rid, name=name) if n else err(404, 'not_found', 'Không tìm thấy phòng')


@bp.delete('/rooms/<int:rid>')
def rooms_delete(rid):
    db = hub().db
    if db.one('SELECT id FROM devices WHERE room_id = ? LIMIT 1', (rid,)):
        return err(409, 'not_empty', 'Phòng còn thiết bị')
    _, n = db.run('DELETE FROM rooms WHERE id = ?', (rid,))
    db.run("DELETE FROM ui_order WHERE kind = 'room' AND item_id = ?", (rid,))
    if n and db.get_setting('voice.default_room_id') == str(rid):
        db.set_setting('voice.default_room_id', '')    # phòng mặc định của giọng nói không còn
    return jsonify(ok=True) if n else err(404, 'not_found', 'Không tìm thấy phòng')


# ---------- Thiết bị ----------
def device_views(did=None):
    """Thiết bị kèm trạng thái ước tính và các nút đã học (theo thứ tự sắp xếp)."""
    db = hub().db
    where, args = ('WHERE d.id = ?', (did,)) if did else ('', ())
    rows = db.all('SELECT d.id, d.room_id, d.type, d.name, d.brand, d.slave_id FROM devices d '
                  "LEFT JOIN ui_order o ON o.kind = 'device' AND o.item_id = d.id %s "
                  'ORDER BY d.room_id, o.pos IS NULL, o.pos, d.id' % where, args)
    states = {r['device_id']: r for r in db.all('SELECT * FROM device_state')}
    cmds = {}
    for c in db.all("SELECT c.id, c.device_id, c.key, c.label, c.kind FROM commands c "
                    "LEFT JOIN ui_order o ON o.kind = 'command' AND o.item_id = c.id ORDER BY o.pos IS NULL, o.pos, c.id"):
        cmds.setdefault(c.pop('device_id'), []).append(c)
    for r in rows:
        r['state'] = actions.public(actions.complete(states.get(r['id']), r['type']))
        r['commands'] = cmds.get(r['id'], [])
        r['command_count'] = len(r['commands'])
        r['codec'] = None
        r['cool_only'] = False
        if r['type'] == 'ac':                # điều hòa có giao thức đã biết: dựng mã theo trạng thái, không cần học thêm nút
            tpl = ac_codec.template_for(hub().device_keys(r['id']))
            r['codec'] = tpl.name if tpl else None
            r['cool_only'] = hub().cool_only(r['id'])     # 1 chiều: không có chế độ Sưởi
    return rows


@bp.get('/devices')
def devices_list():
    return jsonify(device_views())


@bp.get('/devices/<int:did>')
def devices_get(did):
    v = device_views(did)
    return jsonify(v[0]) if v else err(404, 'not_found', 'Không tìm thấy thiết bị')


@bp.put('/devices/<int:did>/state')
def devices_state(did):
    """Chỉnh lại trạng thái ước tính khi lệch với thiết bị thật (không phát IR). Gửi các trường cần đổi:
    {power, temp, mode, fan, volume, channel, input, mute, freeze, blank}."""
    dev = hub().device_row(did)
    if not dev:
        return err(404, 'not_found', 'Không tìm thấy thiết bị')
    try:
        patch = actions.validate_patch(body(), dev['type'])
        if dev['type'] == 'ac' and 'mode' in patch and patch['mode'] not in hub().ac_modes(did):
            raise actions.BadAction('%s là điều hòa 1 chiều, không có chế độ %s' % (dev['name'], actions.MODE_LABEL[patch['mode']]))
    except actions.BadAction as e:
        return err(400, 'state', str(e))
    st = hub().get_state(dev)
    st.update(patch)
    hub().save_state(did, st)
    return jsonify(device_id=did, state=actions.public(st))


SEND_ERRORS = {
    'offline': (503, 'slave_offline', 'Bộ phát của thiết bị đang mất kết nối'),
    'timeout': (504, 'no_ack', 'Bộ phát không xác nhận'),
    'error': (502, 'slave_error', 'Bộ phát báo lỗi khi phát'),
    'busy': (429, 'busy', 'Bộ phát đang bận'),
    'too_long': (413, 'too_long', 'Mã quá dài cho ESP8266, hãy phát qua Bộ phát tại Pi'),
    'no_slave': (404, 'slave', 'Không tìm thấy bộ phát'),
    'none': (409, 'no_slave', 'Phòng của thiết bị chưa có bộ phát IR. Gán bộ phát ở Cài đặt › Bộ phát IR'),
}
SOURCES = ('web', 'cli')


@bp.post('/devices/<int:did>/action')
def devices_action(did):
    """Một thao tác trên bảng điều khiển: {action, value, slave_id?}. Xem actions.plan().
    Thiết bị chưa học nút cần dùng → 409 missing_key {key, label}."""
    dev = hub().device_row(did)
    if not dev:
        return err(404, 'not_found', 'Không tìm thấy thiết bị')
    b = body()
    sid = b.get('slave_id')
    if sid is not None and not isinstance(sid, str):
        return err(400, 'slave', 'slave_id phải là chuỗi')
    try:
        status, ms, entry, p = hub().do_action(dev, b.get('action'), b.get('value'), source='web', slave_id=sid)
    except actions.MissingKey as e:
        return jsonify(error='missing_key', key=e.key, label=e.label,
                       message='%s chưa học nút “%s”' % (dev['name'], e.label)), 409
    except actions.BadAction as e:
        return err(400, 'invalid', str(e))
    st = actions.public(hub().get_state(dev))
    if status != 'ok':
        code, name, msg = SEND_ERRORS[status]
        return jsonify(error=name, message=msg, label=p.label, state=st), code
    return jsonify(status='ok', label=p.label, latency_ms=ms, presses=len(p.steps), state=st,
                   history_id=entry['id'] if entry else None)


@bp.put('/order')
def set_order():
    """Sắp xếp {kind: room|device|command, ids: [...]} theo thứ tự mới."""
    b, db = body(), hub().db
    table = {'room': 'rooms', 'device': 'devices', 'command': 'commands'}.get(b.get('kind'))
    ids = b.get('ids')
    if not table or not isinstance(ids, list) or not ids or len(ids) > 500 or not all(is_int(i) for i in ids) or len(set(ids)) != len(ids):
        return err(400, 'invalid', 'Dữ liệu sắp xếp không hợp lệ')
    found = db.all('SELECT id FROM %s WHERE id IN (%s)' % (table, ','.join('?' * len(ids))), tuple(ids))
    if len(found) != len(ids):
        return err(400, 'invalid', 'Có mục không tồn tại')
    c = db.connect()
    try:
        with c:
            c.executemany('INSERT OR REPLACE INTO ui_order (kind, item_id, pos) VALUES (?, ?, ?)',
                          [(b['kind'], i, pos) for pos, i in enumerate(ids)])
    finally:
        c.close()
    return jsonify(ok=True)


def _device_body(b, partial=False, current=None):
    """Kiểm tra dữ liệu thiết bị. current = dòng hiện tại khi sửa."""
    db, out = hub().db, {}
    if not partial or 'name' in b:
        out['name'] = text(b.get('name'), 1, 30)
        if not out['name']:
            return None, 'Tên thiết bị từ 1 đến 30 ký tự'
    if not partial or 'type' in b:
        if not isinstance(b.get('type'), str) or not db.one('SELECT code FROM device_types WHERE code = ?', (b['type'],)):
            return None, 'Loại thiết bị không hợp lệ'
        out['type'] = b['type']
    if not partial or 'room_id' in b:
        if not is_int(b.get('room_id')) or not db.one('SELECT id FROM rooms WHERE id = ?', (b['room_id'],)):
            return None, 'Phòng không tồn tại'
        out['room_id'] = b['room_id']
    if 'brand' in b:
        out['brand'] = (b.get('brand') or '').strip()[:24]
    if 'cool_only' in b and not isinstance(b['cool_only'], bool):
        return None, 'cool_only phải là true/false'
    room_id = out.get('room_id', current['room_id'] if current else None)
    if 'slave_id' in b:
        sid = b.get('slave_id') or None
        if sid is not None and not isinstance(sid, str):
            return None, 'Bộ phát không hợp lệ'
        if sid and not db.one('SELECT id FROM slaves WHERE id = ? AND room_id = ?', (sid, room_id)):
            return None, 'Bộ phát phải thuộc cùng phòng với thiết bị'
        out['slave_id'] = sid
    elif current and room_id != current['room_id']:
        out['slave_id'] = None   # đổi phòng → bộ phát gán riêng không còn hợp lệ
    return out, None


def _name_taken(room_id, name, did=None):
    return ci_taken(hub().db.all('SELECT id, name FROM devices WHERE room_id = ?', (room_id,)), 'name', name, did)


@bp.post('/devices')
def devices_create():
    d, e = _device_body(body())
    if e:
        return err(400, 'invalid', e)
    if _name_taken(d['room_id'], d['name']):
        return err(409, 'name_exists', 'Phòng này đã có thiết bị cùng tên')
    did, _ = hub().db.run('INSERT INTO devices (room_id, type, name, brand, slave_id, created_at) VALUES (?, ?, ?, ?, ?, ?)',
                          (d['room_id'], d['type'], d['name'], d.get('brand', ''), d.get('slave_id'), now_ms()))
    hub().reset_state({'id': did, 'type': d['type']})
    if d['type'] == 'ac' and body().get('cool_only'):
        hub().set_cool_only(did, True)
    return jsonify(device_views(did)[0]), 201


@bp.patch('/devices/<int:did>')
def devices_update(did):
    cur = hub().db.one('SELECT * FROM devices WHERE id = ?', (did,))
    if not cur:
        return err(404, 'not_found', 'Không tìm thấy thiết bị')
    d, e = _device_body(body(), partial=True, current=cur)
    if e:
        return err(400, 'invalid', e)
    if ('name' in d or 'room_id' in d) and _name_taken(d.get('room_id', cur['room_id']), d.get('name', cur['name']), did):
        return err(409, 'name_exists', 'Phòng này đã có thiết bị cùng tên')
    if d:
        sets = ', '.join('%s = ?' % k for k in d)
        _, n = hub().db.run('UPDATE devices SET %s WHERE id = ?' % sets, tuple(d.values()) + (did,))
        if not n:
            return err(404, 'not_found', 'Không tìm thấy thiết bị')
        if d.get('type', cur['type']) != cur['type']:
            hub().reset_state({'id': did, 'type': d['type']})     # đổi loại: trạng thái cũ không còn nghĩa
    if 'cool_only' in body():
        hub().set_cool_only(did, body()['cool_only'] and d.get('type', cur['type']) == 'ac')
    return jsonify(device_views(did)[0])


@bp.delete('/devices/<int:did>')
def devices_delete(did):
    _, n = hub().db.run('DELETE FROM devices WHERE id = ?', (did,))
    hub().set_cool_only(did, False)
    hub().db.run("DELETE FROM ui_order WHERE (kind = 'device' AND item_id = ?) OR "
                 "(kind = 'command' AND item_id NOT IN (SELECT id FROM commands))", (did,))
    return jsonify(ok=True) if n else err(404, 'not_found', 'Không tìm thấy thiết bị')


# ---------- Lệnh (nút) ----------
@bp.get('/devices/<int:did>/commands')
def commands_list(did):
    rows = hub().db.all('SELECT c.id, c.device_id, c.key, c.label, c.kind, c.protocol, c.value, c.address, c.command, c.bits, '
                        "c.carrier_khz, c.raw, c.match_pct FROM commands c LEFT JOIN ui_order o ON o.kind = 'command' AND o.item_id = c.id "
                        'WHERE c.device_id = ? ORDER BY o.pos IS NULL, o.pos, c.id', (did,))
    for r in rows:
        r['raw_len'] = len(json.loads(r.pop('raw'))) if r.get('raw') else None
    return jsonify(rows)


@bp.patch('/commands/<int:cid>')
def commands_update(cid):
    label = text(body().get('label'), 1, 20)
    if not label:
        return err(400, 'label', 'Tên nút từ 1 đến 20 ký tự')
    db = hub().db
    c = db.one('SELECT device_id FROM commands WHERE id = ?', (cid,))
    if not c:
        return err(404, 'not_found', 'Không tìm thấy nút')
    if ci_taken(db.all('SELECT id, label FROM commands WHERE device_id = ?', (c['device_id'],)), 'label', label, cid):
        return err(409, 'label_exists', 'Thiết bị đã có nút cùng tên')
    db.run('UPDATE commands SET label = ?, updated_at = ? WHERE id = ?', (label, now_ms(), cid))
    return jsonify(id=cid, label=label)


@bp.delete('/commands/<int:cid>')
def commands_delete(cid):
    _, n = hub().db.run('DELETE FROM commands WHERE id = ?', (cid,))
    hub().db.run("DELETE FROM ui_order WHERE kind = 'command' AND item_id = ?", (cid,))
    return jsonify(ok=True) if n else err(404, 'not_found', 'Không tìm thấy nút')


@bp.post('/send')
def send():
    b = body()
    sid = b.get('slave_id')
    if sid is not None and not isinstance(sid, str):
        return err(400, 'slave', 'slave_id phải là chuỗi')
    res = hub().send_command(b.get('command_id'), source=b.get('source') if b.get('source') in SOURCES else 'web', slave_id=sid)
    if not res:
        return err(404, 'not_found', 'Không tìm thấy lệnh')
    status, ms, entry = res
    if status != 'ok':
        return err(*SEND_ERRORS[status])
    return jsonify(status='ok', latency_ms=ms, history_id=entry['id'])


# ---------- Học mã ----------
@bp.post('/learn')
def learn_start():
    b = body()
    dev = hub().db.one('SELECT * FROM devices WHERE id = ?', (b.get('device_id'),))
    if not dev:
        return err(404, 'not_found', 'Không tìm thấy thiết bị')
    if not KEY_RE.match(b.get('key') or ''):
        return err(400, 'key', 'Mã nút không hợp lệ')
    try:
        s = hub().learn.start(dev, b['key'], force=bool(b.get('force')))
    except ReceiverBusy:
        return err(409, 'receiver_busy', 'Mắt thu đang được dùng để học một nút khác')
    except RuntimeError:
        return err(503, 'ir_receiver', 'Mắt thu IR không hoạt động')
    return jsonify(session=s.id, captures=s.captures, timeout_s=s.timeout_s)


def _session(sid):
    return hub().learn.get(sid)


@bp.get('/learn/<sid>')
def learn_status(sid):
    s = _session(sid)
    return jsonify(s.public()) if s else err(404, 'not_found', 'Phiên học đã kết thúc')


@bp.post('/learn/<sid>/test')
def learn_test(sid):
    s = _session(sid)
    if not s or s.state != 'done':
        return err(409, 'not_ready', 'Chưa có mã để phát thử')
    status, ms = hub().learn.test(s)
    return jsonify(status='ok', latency_ms=ms) if status == 'ok' else err(*SEND_ERRORS[status])


@bp.post('/learn/<sid>/save')
def learn_save(sid):
    s, b = _session(sid), body()
    if not s or s.state != 'done':
        return err(409, 'not_ready', 'Chưa có mã để lưu')
    label = text(b.get('label'), 1, 20)
    if not label:
        return err(400, 'label', 'Tên nút từ 1 đến 20 ký tự')
    cid, why = hub().learn.save(s, label, replace=bool(b.get('replace')))
    if why == 'exists':
        return err(409, 'exists', 'Nút đã có mã')
    if why == 'label_exists':
        return err(409, 'label_exists', 'Thiết bị đã có nút cùng tên')
    return jsonify(id=cid, key=s.key, label=label, library=hub().captures.fill_from_library(s.device['id'], s.key))


@bp.delete('/learn/<sid>')
def learn_cancel(sid):
    hub().learn.cancel(sid)
    return jsonify(ok=True)


# ---------- Hộp chờ tín hiệu (captures) ----------
@bp.post('/captures/listen')
def captures_listen():
    """Thu 3 lần một tín hiệu chưa biết là nút gì; xong tự lưu vào Hộp chờ. {name?, source?, force?}"""
    b = body()
    name = b.get('name') if isinstance(b.get('name'), str) else None
    try:
        s = hub().learn.start(None, None, force=bool(b.get('force')), target='capture', name=name,
                              source=b.get('source') if b.get('source') in SOURCES else 'web')
    except ReceiverBusy:
        return err(409, 'receiver_busy', 'Mắt thu đang được dùng để học một nút khác')
    except RuntimeError:
        return err(503, 'ir_receiver', 'Mắt thu IR không hoạt động')
    return jsonify(session=s.id, captures=s.captures, timeout_s=s.timeout_s)


@bp.get('/captures/listen/<sid>')
def captures_listen_status(sid):
    s = _session(sid)
    if not s or s.target != 'capture':
        return err(404, 'not_found', 'Phiên thu đã kết thúc')
    return jsonify(s.public())


@bp.delete('/captures/listen/<sid>')
def captures_listen_cancel(sid):
    hub().learn.cancel(sid)
    return jsonify(ok=True)


@bp.get('/captures')
def captures_list():
    st = request.args.get('status', 'moi')
    if st not in ('moi', 'da_gan', 'bo_qua', 'all'):
        return err(400, 'status', 'Trạng thái không hợp lệ')
    return jsonify(hub().captures.list(st))


@bp.post('/captures/import')
def captures_import():
    """Nhập file JSON của thư mục temp/ / temp2/. {records: [ {...}, ... ]} → {created, skipped, errors}"""
    recs = body().get('records')
    if not isinstance(recs, list) or not 1 <= len(recs) <= 500:
        return err(400, 'records', 'Cần danh sách 1–500 bản ghi')
    created, skipped, errors = [], [], []
    for i, rec in enumerate(recs):
        try:
            row, new = hub().captures.import_record(rec)
            (created if new else skipped).append(row)
        except ValueError as e:
            errors.append({'index': i, 'message': str(e)})
    return jsonify(created=created, skipped=skipped, errors=errors)


def _capture_or_404(cid):
    row = hub().captures.get(cid)
    return row, (None if row else err(404, 'not_found', 'Không tìm thấy tín hiệu'))


@bp.get('/captures/<int:cid>')
def captures_get(cid):
    row, e = _capture_or_404(cid)
    if e:
        return e
    out = hub().captures.public(row, with_raw=True)
    out['duplicates'] = hub().captures.duplicates(row['code_key'], out['raw'], skip_capture=cid)
    return jsonify(out)


@bp.patch('/captures/<int:cid>')
def captures_update(cid):
    row, e = _capture_or_404(cid)
    if e:
        return e
    b = body()
    name = None
    if 'name' in b:
        name = text(b.get('name'), 1, 60)
        if not name:
            return err(400, 'name', 'Tên từ 1 đến 60 ký tự')
    st = b.get('status')
    if st is not None and st not in ('moi', 'bo_qua'):
        return err(400, 'status', 'Chỉ đặt được moi hoặc bo_qua')
    return jsonify(hub().captures.update(cid, name, st))


@bp.delete('/captures/<int:cid>')
def captures_delete(cid):
    return jsonify(ok=True) if hub().captures.delete(cid) else err(404, 'not_found', 'Không tìm thấy tín hiệu')


@bp.post('/captures/<int:cid>/test')
def captures_test(cid):
    """Phát thử tín hiệu trong Hộp chờ qua một bộ phát (kể cả pi-local). {slave_id}"""
    row, e = _capture_or_404(cid)
    if e:
        return e
    sid = body().get('slave_id')
    slave = hub().db.one('SELECT * FROM slaves WHERE id = ?', (sid,)) if isinstance(sid, str) else None
    if not slave:
        return err(404, 'slave', 'Không tìm thấy bộ phát')
    status, ms = hub().deliver(slave, hub().ir_payload(hub().captures.as_command(row)))
    return jsonify(status='ok', latency_ms=ms) if status == 'ok' else err(*SEND_ERRORS[status])


@bp.post('/captures/<int:cid>/assign')
def captures_assign(cid):
    """Gán tín hiệu thành nút của thiết bị. {device_id, key, label, replace?}"""
    row, e = _capture_or_404(cid)
    if e:
        return e
    b = body()
    dev = hub().db.one('SELECT * FROM devices WHERE id = ?', (b.get('device_id'),)) if is_int(b.get('device_id')) else None
    if not dev:
        return err(404, 'not_found', 'Không tìm thấy thiết bị')
    if not KEY_RE.match(b.get('key') or ''):
        return err(400, 'key', 'Mã nút không hợp lệ')
    label = text(b.get('label'), 1, 20)
    if not label:
        return err(400, 'label', 'Tên nút từ 1 đến 20 ký tự')
    cmd_id, why = hub().captures.assign(cid, dev['id'], b['key'], label, replace=bool(b.get('replace')))
    if why == 'exists':
        return err(409, 'exists', 'Nút đã có mã')
    if why == 'label_exists':
        return err(409, 'label_exists', 'Thiết bị đã có nút cùng tên')
    return jsonify(id=cmd_id, device_id=dev['id'], key=b['key'], label=label,
                   library=hub().captures.fill_from_library(dev['id'], b['key']))


@bp.post('/captures/<int:cid>/link')
def captures_link(cid):
    """Dùng lại nút cũ trùng mã: {command_id}. Tín hiệu chuyển 'da_gan' vào nút đó, không tạo nút mới."""
    row, e = _capture_or_404(cid)
    if e:
        return e
    b = body()
    if not is_int(b.get('command_id')):
        return err(400, 'command_id', 'Thiếu command_id')
    cmd_id, why = hub().captures.link(cid, b['command_id'])
    if why == 'not_found':
        return err(404, 'not_found', 'Không tìm thấy nút')
    if why == 'not_same':
        return err(409, 'not_same', 'Nút này không cùng mã với tín hiệu')
    return jsonify(id=cmd_id, status='da_gan')


# ---------- Bộ phát ESP8266 ----------
@bp.get('/slaves')
def slaves_list():
    return jsonify([hub().slave_view(r) for r in hub().db.all('SELECT * FROM slaves ORDER BY room_id IS NULL DESC, id')])


@bp.patch('/slaves/<sid>')
def slaves_update(sid):
    b, db = body(), hub().db
    if not db.one('SELECT id FROM slaves WHERE id = ?', (sid,)):
        return err(404, 'not_found', 'Không tìm thấy bộ phát')
    if 'name' in b:
        name = text(b.get('name'), 1, 30)
        if not name:
            return err(400, 'name', 'Tên từ 1 đến 30 ký tự')
        db.run('UPDATE slaves SET name = ? WHERE id = ?', (name, sid))
    if 'room_id' in b:
        rid = b['room_id']
        if rid is not None and not (is_int(rid) and db.one('SELECT id FROM rooms WHERE id = ?', (rid,))):
            return err(400, 'room', 'Phòng không tồn tại')
        # Một phòng có thể có nhiều bộ phát. Thiết bị phòng khác đang gán riêng bộ này → về "Tự động"
        db.run('UPDATE devices SET slave_id = NULL WHERE slave_id = ? AND room_id IS NOT ?', (sid, rid))
        db.run('UPDATE slaves SET room_id = ? WHERE id = ?', (rid, sid))
    return jsonify(hub().slave_view(db.one('SELECT * FROM slaves WHERE id = ?', (sid,))))


@bp.delete('/slaves/<sid>')
def slaves_delete(sid):
    db = hub().db
    s = db.one('SELECT * FROM slaves WHERE id = ?', (sid,))
    if not s:
        return err(404, 'not_found', 'Không tìm thấy bộ phát')
    if hub().is_local(s):
        return err(409, 'local', 'Bộ phát tại Pi là phần cứng của bộ trung tâm, không xoá được')
    if s['online']:
        return err(409, 'online', 'Chỉ xoá được bộ phát đang mất kết nối')
    db.run('DELETE FROM slaves WHERE id = ?', (sid,))   # devices.slave_id tự về NULL
    return jsonify(ok=True)


@bp.post('/slaves/<sid>/identify')
def slaves_identify(sid):
    s = hub().db.one('SELECT * FROM slaves WHERE id = ?', (sid,))
    if not s:
        return err(404, 'not_found', 'Không tìm thấy bộ phát')
    if hub().is_local(s):
        return err(400, 'not_supported', 'Bộ phát tại Pi không có đèn nhận biết')
    if not s['online']:
        return err(503, 'slave_offline', 'Bộ phát mất kết nối')
    hub().transport.identify(sid)
    return jsonify(ok=True)


# ---------- Lịch sử, giọng nói ----------
HISTORY_FILTERS = {'voice': "source = 'voice'", 'typed': "source = 'typed'", 'web': "source = 'web'", 'cli': "source = 'cli'",
                   'fail': "status <> 'ok'"}


@bp.get('/history')
def history_list():
    """Mới nhất trước. Trang sau: ?before=<at>&before_id=<id> của dòng cuối trang trước.
    ?filter=voice (giọng nói) | typed (gõ lệnh) | web (bấm nút) | cli (lệnh ir) | fail"""
    a = request.args
    limit = min(max(a.get('limit', 60, type=int), 1), 500)
    where, args = [], []
    if a.get('filter') in HISTORY_FILTERS:
        where.append(HISTORY_FILTERS[a['filter']])
    before = a.get('before', type=int)
    if before is not None:
        where.append('(at < ? OR (at = ? AND id < ?))')
        args += [before, before, a.get('before_id', 2 ** 62, type=int)]
    sql = 'SELECT * FROM history %s ORDER BY at DESC, id DESC LIMIT ?' % ('WHERE ' + ' AND '.join(where) if where else '')
    return jsonify(hub().db.all(sql, tuple(args) + (limit,)))


@bp.get('/voice')
def voice_get():
    return jsonify(hub().voice.public())


@bp.post('/voice')
def voice_set():
    b = body()
    if 'sensitivity' in b and b['sensitivity'] not in ('low', 'mid', 'high'):
        return err(400, 'sensitivity', 'Độ nhạy không hợp lệ')
    rid = b.get('default_room_id')
    if rid is not None and not (is_int(rid) and hub().db.one('SELECT id FROM rooms WHERE id = ?', (rid,))):
        return err(400, 'default_room', 'Phòng không tồn tại')
    hub().voice.update(b)
    return jsonify(hub().voice.public())


@bp.post('/voice/text')
def voice_text():
    """Câu lệnh từ ô Gõ lệnh (source = typed; voice = thử như câu nói, dùng khi kiểm thử): {text, source, device_id?}.
    device_id = thiết bị đang mở trên giao diện, dùng khi câu khớp nhiều thiết bị."""
    b = body()
    t = b.get('text')
    if not isinstance(t, str) or not t.strip():
        return err(400, 'text', 'Thiếu câu lệnh')
    src = b.get('source') if b.get('source') in ('voice', 'typed') else 'typed'
    prefer = b.get('device_id') if is_int(b.get('device_id')) else None
    return jsonify(hub().voice.handle_text(t, src, client=request.headers.get('X-Client-Id'), prefer=prefer))


@bp.get('/timers')
def timers_list():
    return jsonify(hub().timers.list())


@bp.delete('/timers/<int:tid>')
def timers_delete(tid):
    if not hub().timers.cancel([tid]):
        return err(404, 'not_found', 'Hẹn giờ không còn (đã chạy hoặc đã hủy)')
    return jsonify(ok=True)


# ---------- Chỉ có khi IRHUB_SIMULATE=1: điều khiển thiết bị giả để thử ----------
dev = Blueprint('dev', __name__, url_prefix='/api/dev')


@dev.post('/voice')
def dev_voice():
    h = hub()
    h.events.publish('voice', {'state': 'listening'})
    h.voice.handle_text(body().get('text', ''), 'voice', from_module=True)
    return jsonify(ok=True)


@dev.post('/slaves/<sid>')
def dev_slave(sid):
    hub().transport.set_online(sid, bool(body().get('online')))
    return jsonify(ok=True)


@dev.post('/sim')
def dev_sim():
    """{"ir": "ok|mismatch|timeout", "ack": "ok|fail", "voice_module": true|false}"""
    h, b = hub(), body()
    if b.get('ir') in ('ok', 'mismatch', 'timeout'):
        h.receiver.mode = b['ir']
    if b.get('ack') in ('ok', 'fail'):
        h.sim_fail_ack = b['ack'] == 'fail'
    if 'voice_module' in b:
        h.voice.module_online = bool(b['voice_module'])
    return jsonify(ir=h.receiver.mode, ack='fail' if h.sim_fail_ack else 'ok', voice_module=h.voice.module_online)
