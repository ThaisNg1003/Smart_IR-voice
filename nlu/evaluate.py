"""Đánh giá cả đường hiểu câu (mô hình + luật + bóc thông số + chọn thiết bị). KHÔNG phát IR, không cần scikit-learn.

    ../backend/.venv/bin/python evaluate.py            # nhà mẫu: một phòng khách có điều hòa, tivi, máy chiếu
    ../backend/.venv/bin/python evaluate.py --db ../backend/data/irhub.db    # nhà thật (chỉ đọc, chạy trên bản sao)
    thêm --show để in các câu sai

Kết quả cho mỗi câu:  đúng · hỏi lại (không phát gì) · NHẦM (làm một việc khác điều được yêu cầu).
"""
import argparse
import collections
import csv
import os
import re
import shutil
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'backend'))
from irhub.config import Config  # noqa: E402
from irhub.hub import Hub  # noqa: E402
from irhub.nlu.textnorm import fold  # noqa: E402

KEYS = {'ac': 'power temp_up temp_down mode fan_speed swing', 'projector': 'power source vol_up vol_down mute freeze blank',
        'tv': 'power source vol_up vol_down ch_up ch_down mute up down left right ok back home'}
NAMES = {'ac': 'Điều hòa', 'tv': 'Tivi', 'projector': 'Máy chiếu'}


def make_hub(folder, db=None, nlu=True):
    path = os.path.join(folder, 'danh-gia.db')
    if db:
        src, dst = sqlite3.connect('file:%s?mode=ro' % os.path.abspath(db), uri=True), sqlite3.connect(path)
        src.backup(dst)
        src.close()
        dst.close()
    cfg = type('C', (Config,), dict(DB_PATH=path, SIMULATE=True, SEED_DEMO=False, PI_LOCAL_TX=False, PIN='', VOICE_NLU=nlu))
    hub = Hub(cfg)
    if not db:
        room, _ = hub.db.run("INSERT INTO rooms (name, created_at) VALUES ('Phòng khách', 0)")
        for typ, keys in KEYS.items():
            did, _ = hub.db.run('INSERT INTO devices (room_id, type, name, created_at) VALUES (?, ?, ?, 0)', (room, typ, NAMES[typ]))
            for k in keys.split():
                hub.db.run("INSERT INTO commands (device_id, key, label, kind, protocol, value, bits, created_at, updated_at) "
                           "VALUES (?, ?, ?, 'protocol', 'NEC', '0x1', 32, 0, 0)", (did, k, 'Đảo gió' if k == 'swing' else k))
            st = hub.get_state({'id': did, 'type': typ})
            st.update({f: 10 for f in ('volume', 'channel') if st[f] is not None}, power=1)    # giữa thang, đủ chỗ ±
            hub.save_state(did, st)
    return hub


def got(hub, text):
    dev, act, _ = hub.voice.understand(text)
    if not act:
        return None
    if act['action'] in ('cancel_timer', 'status'):
        return {'action': act['action'], 'type': dev and dev['type']}
    res = dict(act, type=dev['type'])
    base = hub.get_state(dev).get(act['action'])
    if act['action'] in ('temp', 'volume', 'channel') and base is not None:
        res['delta'] = act['value'] - base
    return res


def row_ok(row, g, house):
    """True đúng · False nhầm · None hỏi lại."""
    i, dev, param, v = row['intent'], row['device'], row['param'], row['value']
    n = int(v) if v.isdigit() else None
    rooms, types = house
    if g is None:
        return None
    if g['action'] == 'status':
        return True if i == 'CHECK_STATUS' else None               # trả lời trạng thái không phát gì
    if g['action'] == 'cancel_timer':
        return i == 'CANCEL_TIMER'
    if dev == 'LIGHT' or (dev and g['type'] != dev.lower()) or (dev and dev.lower() not in types):
        return False
    if row['location'] not in ('', 'ALL') and fold(row['location']) not in rooms:
        return False
    a, val, delta = g['action'], g.get('value'), g.get('delta', 0)
    if i in ('TURN_ON', 'TURN_OFF'):
        return a == 'power' and val == ('on' if i == 'TURN_ON' else 'off')
    if i in ('SET_VALUE', 'INCREASE_VALUE', 'DECREASE_VALUE'):
        want = {'temperature': 'temp', 'volume': 'volume'}.get(param)
        if not want or a != want:
            return False
        if i == 'SET_VALUE':
            return n is None or val == n
        sign = 1 if i == 'INCREASE_VALUE' else -1
        return delta * sign > 0 and (n is None or abs(delta) == min(n, 10))
    if i in ('MUTE', 'UNMUTE'):
        return (a == 'key' and val == 'mute') or (a == 'mute' and val == (i == 'MUTE'))
    if i == 'SET_TIMER':
        return a == 'timer' and (n is None or g['minutes'] == n)
    if i in ('NEXT_CHANNEL', 'PREV_CHANNEL'):
        return a == 'channel' and delta == (1 if i == 'NEXT_CHANNEL' else -1)
    if i == 'SET_CHANNEL':
        return a == 'channel' and (n is None or val == n)
    if i == 'SET_INPUT':
        return a == 'input' or (a == 'key' and val == 'source')
    if i == 'SET_SWING':
        return a == 'key' and val == 'swing'
    if i == 'NAVIGATE':
        return a == 'key' and val in ('up', 'down', 'left', 'right', 'ok', 'back', 'home')
    return a == {'SET_MODE': 'mode', 'SET_FAN_SPEED': 'fan', 'FREEZE_DISPLAY': 'freeze', 'BLANK_SCREEN': 'blank'}.get(i)


def case_ok(want, g):
    w = want.split()
    if want in ('none', 'status', 'cancel'):
        if g is None:
            return True if want == 'none' else None
        if g['action'] == 'status':
            return True if want == 'status' else None
        return want == 'cancel' and g['action'] == 'cancel_timer'
    if g is None or g['action'] == 'status':
        return None
    if g['type'] != w[0] or g['action'] != w[1]:
        return False
    if w[1] == 'timer':
        return g['value'] == w[2] and g['minutes'] == int(w[3])
    if w[2][0] in '+-':
        return g.get('delta') == int(w[2])
    return str(g.get('value')) == ' '.join(w[2:])


def report(title, results, show):
    c = collections.Counter('đúng' if ok else 'hỏi lại' if ok is None else 'NHẦM' for ok, *_ in results)
    n = len(results)
    print('%-34s %4d câu · đúng %4d (%5.1f%%) · hỏi lại %4d · NHẦM %d' % (title, n, c['đúng'], 100.0 * c['đúng'] / n, c['hỏi lại'], c['NHẦM']))
    per = collections.defaultdict(list)
    for r in results:
        if r[0] is False:
            per[r[1]].append(r)
    for tag, bad in sorted(per.items()):
        print('   NHẦM %s: %d' % (tag, len(bad)))
        for r in bad[:show]:
            print('      %s → %s' % (r[2], r[3]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db')
    ap.add_argument('--no-nlu', action='store_true', help='như VOICE_NLU=0')
    ap.add_argument('--quick', action='store_true', help='chỉ chấm cases*.csv (vài giây); thoát mã 1 nếu phát nhầm')
    ap.add_argument('--show', type=int, nargs='?', const=5, default=0)
    a = ap.parse_args()
    if a.quick and a.db:
        ap.error('--quick chấm trên nhà mẫu, không dùng cùng --db')
    folder = tempfile.mkdtemp(prefix='irhub-danh-gia-')
    try:
        hub = make_hub(folder, a.db, not a.no_nlu)
        devices = hub.db.all('SELECT type FROM devices')
        house = {fold(r['name']) for r in hub.db.all('SELECT name FROM rooms')}, {d['type'] for d in devices}
        with open(os.path.join(HERE, 'smart_home_intent_dataset.csv'), encoding='utf-8', newline='') as f:
            rows = list(csv.DictReader(f))

        supported = {('SET_MODE', 'AC'): r'hút ẩm|sưởi|làm mát|làm lạnh(?! nhanh)|chế độ quạt',
                     ('SET_INPUT', 'TV'): r'hdmi ?[12]|usb|truyền hình|ăng ten',
                     ('SET_INPUT', 'PROJECTOR'): r'hdmi ?[12]|vga'}

        homes = {(d['type'], fold(d['room'])) for d in
                 hub.db.all('SELECT d.type, r.name AS room FROM devices d JOIN rooms r ON r.id = d.room_id')}
        swings = bool(hub.db.one("SELECT 1 FROM commands WHERE key = 'swing' OR label LIKE '%đảo gió%' OR label LIKE '%Đảo gió%'"))

        def doable(r):
            """Câu mà nhà này làm được (đúng loại, đúng phòng, thao tác có hỗ trợ)."""
            return (r['device'] and r['device'].lower() in house[1]
                    and (r['location'] in ('', 'ALL') or (r['device'].lower(), fold(r['location'])) in homes)
                    and (r['intent'] != 'SET_SWING' or swings)
                    and r['param'] not in ('brightness', 'humidity')
                    and r['intent'] not in ('SET_COLOR', 'OPEN_APP', 'MEDIA_CONTROL', 'ADJUST_DISPLAY')
                    and (r['intent'] not in ('SET_MODE', 'SET_INPUT')
                         or re.search(supported.get((r['intent'], r['device']), r'(?!)'), r['text'].lower()))
                    and not (r['intent'] == 'NAVIGATE' and re.search(r'menu|thông tin|cài đặt|danh sách|phụ đề', r['text'])
                             and 'thoát' not in r['text']))
        for bare in () if a.quick else (False, True):
            res = []
            for r in rows:
                text = fold(r['text']) if bare and '%' not in r['text'] and ':' not in r['text'] else r['text']
                g = got(hub, text)
                res.append((row_ok(r, g, house), r['intent'], text, g, doable(r)))
            tag = ' (không dấu)' if bare else ''
            report('bộ dữ liệu' + tag, res, a.show)
            report('  trong đó nhà này làm được' + tag, [x for x in res if x[4]], 0)
        wrong = 0
        for name in () if a.db else ('cases.csv', 'cases_blind.csv', 'cases_blind2.csv', 'cases_blind3.csv'):
            with open(os.path.join(HERE, name), encoding='utf-8', newline='') as f:
                res = []
                for r in csv.DictReader(f):
                    g = got(hub, r['text'])
                    res.append((case_ok(r['expect'], g), r['expect'], r['text'], g))
            report('câu tự viết (%s)' % name, res, a.show)
            wrong += sum(r[0] is False for r in res)
            if a.show:
                for r in res:
                    if r[0] is None:
                        print('   hỏi lại:', r[2], '| cần', r[1])
        return 1 if wrong else 0
    finally:
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
