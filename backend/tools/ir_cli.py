#!/usr/bin/env python3
"""Lệnh terminal `ir` cho bộ trung tâm (chạy trên Pi, cùng máy với backend). Chỉ dùng thư viện có sẵn của Python.

Gọi REST API của backend (mặc định http://localhost:8000), nên dùng chung database với giao diện web:
học ở terminal thì giao diện thấy ngay, và ngược lại.

  ir kiemtra                                   backend, MQTT, mắt thu, phát tại Pi, bộ phát online
  ir hoc [ten]                                 thu 3 lần → Hộp chờ (phân tích được / chưa phân tích được)
  ir hoc --gan "phong khach/dieu hoa/bat"      thu 3 lần → lưu thẳng thành nút của thiết bị
  ir ds                                        nút đã lưu + tín hiệu trong Hộp chờ
  ir phat "phong khach/tivi/am luong +"        phát (backend tự chọn bộ phát của thiết bị)
  ir phat "…" --qua pi-local | esp-a1f3c2      ép phát qua một bộ phát
  ir phat "…" --lap 5 --cach 300               phát 5 lần, cách nhau 300 ms
  ir phat-tam <id> --qua pi-local              phát thử một tín hiệu trong Hộp chờ
  ir gan <id> "phong khach/dieu hoa/bat"       gán tín hiệu trong Hộp chờ thành nút
  ir dunglai <id>                              tín hiệu trùng mã một nút đã lưu → dùng lại nút đó, không tạo nút mới
  ir xuat [thu_muc]                            xuất Hộp chờ ra temp/ (phân tích được) và temp2/ (RAW)
  ir nhap <thu_muc>                            nhập file .json của temp/, temp2/ vào Hộp chờ (chạy lại không nhân đôi)

Tên phòng / thiết bị / nút so không phân biệt hoa thường, có dấu hay không dấu, theo mã nút (power, vol_up…)
hoặc theo tên nút. Mã PIN (nếu backend đặt IRHUB_PIN) đọc từ biến môi trường hoặc backend/.env.
"""
import argparse
import glob
import http.cookiejar
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def dotenv():
    out = {}
    try:
        with open(os.path.join(BACKEND, '.env'), encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    k, v = line.split('=', 1)
                    out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


ENV = dotenv()
URL = os.getenv('IRHUB_URL') or 'http://localhost:%s' % (os.getenv('IRHUB_PORT') or ENV.get('IRHUB_PORT') or '8000')
PIN = os.getenv('IRHUB_PIN', ENV.get('IRHUB_PIN', ''))


class Fail(Exception):
    pass


class Api:
    def __init__(self, base):
        self.base = base.rstrip('/')
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.logged_in = False

    def call(self, method, path, body=None, timeout=20):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={'Content-Type': 'application/json'} if data else {})
        try:
            with self.opener.open(req, timeout=timeout) as r:
                return json.loads(r.read().decode() or '{}')
        except urllib.error.HTTPError as e:
            try:
                j = json.loads(e.read().decode() or '{}')
            except ValueError:
                j = {}
            if e.code == 401 and j.get('error') == 'auth' and not self.logged_in:
                self.login()
                return self.call(method, path, body, timeout)
            raise Fail(j.get('message') or 'Lỗi HTTP %d' % e.code) from None
        except urllib.error.URLError as e:
            raise Fail('Không kết nối được backend %s (%s). Backend đã chạy chưa? systemctl status irhub' % (self.base, e.reason)) from None

    def login(self):
        self.logged_in = True
        if not PIN:
            raise Fail('Backend yêu cầu mã PIN: đặt IRHUB_PIN trong backend/.env hoặc biến môi trường')
        self.call('POST', '/api/login', {'pin': PIN})


api = Api(URL)


# ---------- tìm phòng / thiết bị / nút theo tên ----------
def norm(s):
    s = unicodedata.normalize('NFD', str(s or '')).replace('đ', 'd').replace('Đ', 'D').replace('−', '-')
    s = ''.join(ch for ch in s if unicodedata.category(ch) != 'Mn').lower()
    return re.sub(r'[^a-z0-9+\-]', '', s)


def pick(items, word, fields, what):
    w = norm(word)
    hits = [x for x in items if any(norm(x.get(f)) == w for f in fields)]
    if not hits:
        hits = [x for x in items if any(w and w in norm(x.get(f)) for f in fields)]
    if len(hits) == 1:
        return hits[0]
    names = ', '.join(sorted({str(x.get(fields[0])) for x in (hits or items)}))
    raise Fail('%s "%s" %s. Có: %s' % (what, word, 'không rõ, trùng nhiều' if hits else 'không tìm thấy', names or '(trống)'))


def resolve(path, need_command=True):
    """'phong/thiet bi/nut' → (room, device, command | None, tên nút gõ vào)."""
    parts = [p.strip() for p in path.split('/')]
    if len(parts) != 3 or not all(parts):
        raise Fail('Đường dẫn phải có dạng "phòng/thiết bị/nút", ví dụ "phong khach/dieu hoa/bat"')
    rooms = api.call('GET', '/api/rooms')
    room = pick(rooms, parts[0], ['name'], 'Phòng')
    devs = [d for d in api.call('GET', '/api/devices') if d['room_id'] == room['id']]
    types = {t['code']: t['label'] for t in api.call('GET', '/api/device-types')}
    for d in devs:
        d['type_label'] = types.get(d['type'], d['type'])
    dev = pick(devs, parts[1], ['name', 'type_label', 'type'], 'Thiết bị')
    cmds = api.call('GET', '/api/devices/%d/commands' % dev['id'])
    try:
        cmd = pick(cmds, parts[2], ['label', 'key'], 'Nút')
    except Fail:
        if need_command:
            raise
        cmd = None
    return room, dev, cmd, parts[2], cmds


def free_custom_key(cmds):
    used = {c['key'] for c in cmds}
    n = 1
    while 'custom_%d' % n in used:
        n += 1
    return 'custom_%d' % n


def ask(q, yes):
    if yes:
        return True
    try:
        return input(q + ' (c/k): ').strip().lower() in ('c', 'co', 'có', 'y', 'yes')
    except (EOFError, OSError):                     # không có bàn phím (chạy từ script): coi như "không"
        return False


# ---------- in ----------
def describe(capture_or_decoded, raw_len=None):
    c = capture_or_decoded or {}
    if c.get('protocol'):
        return 'Phân tích được: %s %s (%s bit) · mã chuẩn %s' % (c['protocol'], c.get('value'), c.get('bits'), c.get('code_key', ''))
    return 'Chưa phân tích được: RAW %s giá trị · mã chuẩn %s' % (c.get('raw_len', raw_len), c.get('code_key', ''))


def show_hints(s):
    """In gợi ý từ thư viện mã và các mã trùng (kết quả so sánh)."""
    g = s.get('goi_y') or (s.get('capture') or {}).get('goi_y')
    if g:
        print('  Gợi ý từ thư viện mã: %s' % g['text'])
    dup = s.get('duplicates') or {}
    for d in dup.get('commands', []):
        print('  Trùng mã với nút #%d "%s" của %s · %s' % (d['id'], d['label'], d['room'], d['device']))
    for d in dup.get('captures', []):
        print('  Trùng mã với tín hiệu #%d "%s" trong Hộp chờ' % (d['id'], d['name']))


def poll(path, label):
    last = -1
    while True:
        s = api.call('GET', path)
        if s['count'] != last and s['state'] == 'waiting':
            last = s['count']
            print('  %s: đã thu %d/%d lần%s' % (label, s['count'], s['captures'], ' — hãy bấm nút trên remote' if not s['count'] else ''))
        if s['state'] != 'waiting':
            return s
        time.sleep(0.25)


def learn_fail(s):
    if s['state'] == 'mismatch':
        raise Fail('Các lần thu không giống nhau (khớp %s%%). Bấm dứt khoát, cách mắt thu 5–30 cm, che bớt ánh sáng.' % s.get('match_pct'))
    if s['state'] == 'timeout':
        raise Fail('Hết giờ, không thu đủ tín hiệu. Kiểm tra dây mắt thu (OUT → pin 11) và chĩa remote gần hơn.')
    raise Fail('Thu không thành công (%s)' % s['state'])


# ---------- các lệnh ----------
def cmd_kiemtra(a):
    s = api.call('GET', '/api/system')
    ok = lambda v: 'OK' if v == 'ok' else ('TẮT' if v == 'off' else 'LỖI')   # noqa: E731
    print('Backend : %s · phiên bản %s · CSDL v%s%s' % (URL, s['version'], s['db_schema'], ' · GIẢ LẬP' if s.get('simulate') else ''))
    print('MQTT    : %s' % ok(s['mqtt']))
    print('Mắt thu : %s · %s %s' % (ok(s['ir_receiver']), s.get('ir_backend', ''), s.get('ir_rx_device') or ''))
    print('Phát Pi : %s %s' % (ok(s.get('pi_local', 'off')), s.get('pi_local_device') or ''))
    print('Hộp chờ : %s tín hiệu mới' % s.get('captures_new', 0))
    rooms = {r['id']: r['name'] for r in api.call('GET', '/api/rooms')}
    for sl in api.call('GET', '/api/slaves'):
        print('Bộ phát : %-12s %-8s %s · %s' % (sl['id'], 'online' if sl['online'] else 'OFFLINE',
                                                 sl['name'], rooms.get(sl['room_id'], 'chưa gán phòng')))


def cmd_hoc(a):
    if a.gan:
        room, dev, cmd, word, cmds = resolve(a.gan, need_command=False)
        key, label = (cmd['key'], cmd['label']) if cmd else (free_custom_key(cmds), word[:20])
        if cmd and not ask('Nút "%s" của %s đã có mã. Học lại?' % (label, dev['name']), a.yes):
            raise Fail('Đã hủy')
        r = api.call('POST', '/api/learn', {'device_id': dev['id'], 'key': key, 'force': a.force})
        print('Học nút "%s" cho %s · %s. Bấm nút trên remote %d lần (%d giây).' % (label, room['name'], dev['name'], r['captures'], r['timeout_s']))
        s = poll('/api/learn/' + r['session'], label)
        if s['state'] != 'done':
            learn_fail(s)
        print('  ' + describe(dict(s.get('decoded') or {}, code_key=s.get('code_key', '')), s.get('raw_len')) + ' · khớp %s%%' % s.get('match_pct'))
        show_hints(s)
        dups = (s.get('duplicates') or {}).get('commands', [])
        if dups and not ask('Mã này đã là nút khác (xem trên). Vẫn lưu thêm cho nút "%s"?' % label, a.yes):
            api.call('DELETE', '/api/learn/' + r['session'])
            raise Fail('Đã hủy, không lưu')
        api.call('POST', '/api/learn/%s/save' % r['session'], {'label': label, 'replace': bool(cmd)})
        print('Đã lưu nút "%s" (%s).' % (label, key))
        return
    r = api.call('POST', '/api/captures/listen', {'name': a.ten, 'source': 'cli', 'force': a.force})
    print('Thu tín hiệu vào Hộp chờ. Bấm nút trên remote %d lần (%d giây).' % (r['captures'], r['timeout_s']))
    s = poll('/api/captures/listen/' + r['session'], a.ten or 'tín hiệu')
    if s['state'] != 'done':
        learn_fail(s)
    c = s['capture']
    print('  ' + describe(c) + ' · khớp %s%%' % s.get('match_pct'))
    show_hints(s)
    old = (s.get('duplicates') or {}).get('commands', [])
    if len(old) == 1 and ask('Dùng lại nút "%s" có sẵn (không tạo nút mới)?' % old[0]['label'], a.yes):
        api.call('POST', '/api/captures/%d/link' % c['id'], {'command_id': old[0]['id']})
        print('Đã dùng lại nút "%s" của %s · %s. Phát: ir phat "%s/%s/%s"'
              % (old[0]['label'], old[0]['room'], old[0]['device'], old[0]['room'], old[0]['device'], old[0]['label']))
        return
    print('Đã lưu vào Hộp chờ: #%d "%s" (%s). Gán thành nút: ir gan %d "phòng/thiết bị/nút"'
          % (c['id'], c['name'], 'phân tích được' if c['kind'] == 'protocol' else 'chưa phân tích được', c['id']))


def cmd_ds(a):
    rooms = {r['id']: r['name'] for r in api.call('GET', '/api/rooms')}
    for d in api.call('GET', '/api/devices'):
        print('%s / %s (%s)' % (rooms.get(d['room_id'], '?'), d['name'], d.get('brand') or d['type']))
        for c in api.call('GET', '/api/devices/%d/commands' % d['id']):
            kind = '%s %s' % (c['protocol'], c['value']) if c['kind'] == 'protocol' else 'RAW %s' % (c.get('raw_len') or '')
            print('    #%-4d %-20s %-12s %s' % (c['id'], c['label'], c['key'], kind))
    caps = api.call('GET', '/api/captures')
    print('Hộp chờ: %d tín hiệu mới' % len(caps))
    for c in caps:
        print('    #%-4d %-28s %s' % (c['id'], c['name'], describe(c)))
        if c.get('goi_y'):
            print('          gợi ý: %s' % c['goi_y']['text'])
        for d in (c.get('duplicates') or {}).get('commands', []):
            print('          trùng nút #%d "%s" (%s · %s) → ir dunglai %d' % (d['id'], d['label'], d['room'], d['device'], c['id']))


def cmd_phat(a):
    room, dev, cmd, _, _ = resolve(a.duong_dan)
    for i in range(max(1, a.lap)):
        if i:
            time.sleep(a.cach / 1000.0)
        body = {'command_id': cmd['id'], 'source': 'cli'}
        if a.qua:
            body['slave_id'] = a.qua
        r = api.call('POST', '/api/send', body)
        print('Đã phát "%s" · %s · %s%s · %s ms' % (cmd['label'], room['name'], dev['name'],
                                                   ' (%d/%d)' % (i + 1, a.lap) if a.lap > 1 else '', r.get('latency_ms')))


def cmd_phat_tam(a):
    r = api.call('POST', '/api/captures/%d/test' % a.id, {'slave_id': a.qua})
    print('Đã phát thử tín hiệu #%d qua %s · %s ms' % (a.id, a.qua, r.get('latency_ms')))


def cmd_dunglai(a):
    full = api.call('GET', '/api/captures/%d' % a.id)
    old = full['duplicates']['commands']
    if a.nut:
        _, dev, cmd, _, _ = resolve(a.nut)
        old = [d for d in old if d['id'] == cmd['id']]
        if not old:
            raise Fail('Nút "%s" của %s không cùng mã với tín hiệu #%d' % (cmd['label'], dev['name'], a.id))
    if not old:
        raise Fail('Tín hiệu #%d không trùng nút nào. Gán thành nút mới: ir gan %d "phòng/thiết bị/nút"' % (a.id, a.id))
    if len(old) > 1:
        raise Fail('Trùng nhiều nút: %s. Chọn một: ir dunglai %d --nut "phòng/thiết bị/nút"'
                   % (', '.join('"%s/%s/%s"' % (d['room'], d['device'], d['label']) for d in old), a.id))
    api.call('POST', '/api/captures/%d/link' % a.id, {'command_id': old[0]['id']})
    print('Đã dùng lại nút "%s" của %s · %s cho tín hiệu #%d.' % (old[0]['label'], old[0]['room'], old[0]['device'], a.id))


def cmd_gan(a):
    room, dev, cmd, word, cmds = resolve(a.duong_dan, need_command=False)
    key, label = (cmd['key'], cmd['label']) if cmd else (free_custom_key(cmds), word[:20])
    if cmd and not ask('Nút "%s" đã có mã. Ghi đè?' % label, a.yes):
        raise Fail('Đã hủy')
    api.call('POST', '/api/captures/%d/assign' % a.id, {'device_id': dev['id'], 'key': key, 'label': label, 'replace': bool(cmd)})
    print('Đã gán tín hiệu #%d thành nút "%s" của %s · %s.' % (a.id, label, room['name'], dev['name']))


def safe_name(s):
    return re.sub(r'[^a-z0-9_]+', '_', norm(s).replace('-', '_')).strip('_') or 'tin_hieu'


def cmd_xuat(a):
    n = 0
    for c in api.call('GET', '/api/captures?status=all'):
        full = api.call('GET', '/api/captures/%d' % c['id'])
        sub = 'temp' if c['kind'] == 'protocol' else 'temp2'
        os.makedirs(os.path.join(a.thu_muc, sub), exist_ok=True)
        rec = {'ten': c['name'], 'thoi_gian': time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(c['at'] / 1000)), 'nguon_thu': 'pi4',
               'trang_thai': 'da_phan_tich' if c['kind'] == 'protocol' else 'chua_phan_tich', 'ma_chuan': c['code_key'],
               'giao_thuc': c['protocol'] or 'UNKNOWN', 'so_bit': c['bits'], 'dia_chi': c['address'], 'lenh': c['command'],
               'gia_tri_hex': c['value'], 'khz': c['carrier_khz'], 'match_pct': c['match_pct'], 'so_gia_tri': c['raw_len'], 'raw': full['raw']}
        path = os.path.join(a.thu_muc, sub, '%s_%d.json' % (safe_name(c['name']), c['id']))
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(rec, f, ensure_ascii=False, indent=2)
        n += 1
    print('Đã xuất %d tín hiệu vào %s/temp và %s/temp2' % (n, a.thu_muc, a.thu_muc))


def cmd_nhap(a):
    files = sorted(set(glob.glob(os.path.join(a.thu_muc, '*.json')) + glob.glob(os.path.join(a.thu_muc, 'temp', '*.json')) +
                       glob.glob(os.path.join(a.thu_muc, 'temp2', '*.json'))))
    if not files:
        raise Fail('Không có file .json trong %s (hoặc %s/temp, %s/temp2)' % (a.thu_muc, a.thu_muc, a.thu_muc))
    recs, bad = [], 0
    for p in files:
        try:
            with open(p, encoding='utf-8') as f:
                recs.append(json.load(f))
        except (OSError, ValueError):
            bad += 1
            print('  Bỏ qua file hỏng: %s' % p)
    created = skipped = 0
    for i in range(0, len(recs), 200):
        r = api.call('POST', '/api/captures/import', {'records': recs[i:i + 200]})
        created += len(r['created'])
        skipped += len(r['skipped'])
        for e in r['errors']:
            bad += 1
            print('  Bỏ qua bản ghi %d: %s' % (i + e['index'], e['message']))
    print('Nhập xong: %d mới, %d đã có (bỏ qua), %d lỗi. Xem: ir ds' % (created, skipped, bad))


def build_parser():
    p = argparse.ArgumentParser(prog='ir', description='Học và phát IR qua bộ trung tâm (Raspberry Pi)')
    sub = p.add_subparsers(dest='lenh', required=True)
    sub.add_parser('kiemtra', help='kiểm tra backend, mắt thu, bộ phát').set_defaults(fn=cmd_kiemtra)
    s = sub.add_parser('hoc', help='thu tín hiệu (vào Hộp chờ, hoặc --gan thẳng vào một nút)')
    s.add_argument('ten', nargs='?', help='tên tạm trong Hộp chờ, vd dieuhoa_on')
    s.add_argument('--gan', metavar='"phòng/thiết bị/nút"')
    s.add_argument('-y', '--yes', action='store_true')
    s.add_argument('--force', action='store_true', help='dừng phiên học khác đang chạy')
    s.set_defaults(fn=cmd_hoc)
    sub.add_parser('ds', help='liệt kê nút và Hộp chờ').set_defaults(fn=cmd_ds)
    s = sub.add_parser('phat', help='phát một nút')
    s.add_argument('duong_dan', metavar='"phòng/thiết bị/nút"')
    s.add_argument('--qua', metavar='BO_PHAT', help='pi-local hoặc mã ESP8266 (esp-…)')
    s.add_argument('--lap', type=int, default=1)
    s.add_argument('--cach', type=int, default=300, help='ms giữa các lần lặp')
    s.set_defaults(fn=cmd_phat)
    s = sub.add_parser('phat-tam', help='phát thử một tín hiệu trong Hộp chờ')
    s.add_argument('id', type=int)
    s.add_argument('--qua', required=True, metavar='BO_PHAT')
    s.set_defaults(fn=cmd_phat_tam)
    s = sub.add_parser('gan', help='gán tín hiệu trong Hộp chờ thành nút')
    s.add_argument('id', type=int)
    s.add_argument('duong_dan', metavar='"phòng/thiết bị/nút"')
    s.add_argument('-y', '--yes', action='store_true')
    s.set_defaults(fn=cmd_gan)
    s = sub.add_parser('dunglai', help='tín hiệu trùng mã nút cũ → dùng lại nút đó')
    s.add_argument('id', type=int)
    s.add_argument('--nut', metavar='"phòng/thiết bị/nút"', help='khi trùng nhiều nút')
    s.set_defaults(fn=cmd_dunglai)
    s = sub.add_parser('xuat', help='xuất Hộp chờ ra temp/ và temp2/')
    s.add_argument('thu_muc', nargs='?', default='.')
    s.set_defaults(fn=cmd_xuat)
    s = sub.add_parser('nhap', help='nhập file .json của temp/, temp2/')
    s.add_argument('thu_muc')
    s.set_defaults(fn=cmd_nhap)
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    try:
        a.fn(a)
        return 0
    except Fail as e:
        print('LỖI: %s' % e)
        return 1
    except KeyboardInterrupt:
        print('\nĐã dừng.')
        return 130


if __name__ == '__main__':
    sys.exit(main())
