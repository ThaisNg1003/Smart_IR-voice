"""Thao tác trên thiết bị → các lần phát IR + trạng thái ước tính.

IR chỉ phát một chiều, thiết bị không báo lại trạng thái, nên bộ trung tâm tự giữ trạng thái ước tính
(bảng device_state) và cập nhật sau mỗi lần phát thành công. Một thao tác của giao diện có thể cần nhiều lần
phát: điều hòa đang 25°C, "Đặt 22°C" = 3 lần Nhiệt độ −; chọn chế độ "Sưởi" = bấm nút Chế độ cho tới khi
vòng tới Sưởi (cool → heat → dry → fan → cool…).

Nút (key) chuẩn theo loại thiết bị:
  mọi loại   power (bật/tắt luân phiên); power_on / power_off nếu remote có nút riêng
  điều hòa   temp_up, temp_down, mode (vòng chế độ), fan_speed (vòng tốc độ gió); mode_<id>, fan_<id> nếu có nút riêng
             temp_16…temp_30 = mã TRẠNG THÁI "Bật 24°C": remote điều hòa gửi cả trạng thái trong mỗi lần bấm, nên
             Nhiệt độ + học từ remote là một nhiệt độ cố định, không phải "tăng 1 độ". Có temp_<n> thì đặt n°C = phát
             đúng mã đó một lần (mã đã kèm bật nguồn). Học: chỉnh remote về n−1 rồi bấm +, −, + (2/3 lần là n°C).
  tivi       vol_up, vol_down, ch_up, ch_down, num_0…num_9, mute, source (vòng nguồn vào), src_<tên>, up, down, left, right, ok, back, home
  máy chiếu  source, src_<tên>, vol_up, vol_down, freeze, blank
  nút tự học custom_1, custom_2…  (thiết bị IR khác: quạt, loa, đèn…)
"""
import re

MODES = [('cool', 'Làm mát'), ('heat', 'Sưởi'), ('dry', 'Hút ẩm'), ('fan', 'Quạt')]
FANS = [('auto', 'Tự động'), ('1', 'Nhẹ'), ('2', 'Vừa'), ('3', 'Mạnh')]
INPUTS = {'tv': ['TV', 'HDMI 1', 'HDMI 2', 'USB'], 'projector': ['HDMI 1', 'HDMI 2', 'VGA']}
MODE_IDS, FAN_IDS = [m for m, _ in MODES], [f for f, _ in FANS]
MODE_LABEL, FAN_LABEL = dict(MODES), dict(FANS)
TEMP_MIN, TEMP_MAX, TEMP_DEFAULT = 16, 30, 25
MAX_STEPS = 50          # một thao tác phát tối đa ngần này lần (vd chuyển từ kênh 1 lên kênh 40)

KEY_LABELS = {
    'power': 'Nguồn', 'power_on': 'Bật', 'power_off': 'Tắt',
    'temp_up': 'Nhiệt độ +', 'temp_down': 'Nhiệt độ −', 'mode': 'Chế độ', 'fan_speed': 'Tốc độ gió',
    'vol_up': 'Âm lượng +', 'vol_down': 'Âm lượng −', 'ch_up': 'Kênh +', 'ch_down': 'Kênh −', 'mute': 'Tắt tiếng',
    'source': 'Nguồn vào', 'up': 'Lên', 'down': 'Xuống', 'left': 'Trái', 'right': 'Phải', 'ok': 'OK',
    'back': 'Quay lại', 'home': 'Trang chủ', 'freeze': 'Dừng hình', 'blank': 'Tắt hình',
}
KEY_LABELS.update({'num_%d' % i: str(i) for i in range(10)})
KEY_LABELS.update({'temp_%d' % t: 'Bật %d°C' % t for t in range(TEMP_MIN, TEMP_MAX + 1)})
KEY_LABELS.update({'mode_%s' % m: 'Chế độ %s' % l for m, l in MODES})
KEY_LABELS.update({'fan_%s' % f: 'Gió %s' % l.lower() for f, l in FANS})

# Danh sách nút ở bước "Học lệnh từ điều khiển gốc" khi thêm thiết bị (power là bắt buộc)
WIZARD_KEYS = {
    'tv': ['power', 'vol_up', 'vol_down', 'ch_up', 'ch_down'],
    'ac': ['power', 'temp_up', 'temp_down', 'mode'],
    'projector': ['power', 'source', 'vol_up', 'vol_down'],
    'other': ['power'],
}
NAV_LABELS = {'up': 'Điều hướng lên', 'down': 'Điều hướng xuống', 'left': 'Điều hướng trái', 'right': 'Điều hướng phải',
              'ok': 'OK', 'back': 'Quay lại', 'home': 'Trang chủ'}

STATE_FIELDS = ('power', 'temp', 'mode', 'fan', 'volume', 'channel', 'input', 'mute', 'freeze', 'blank')
BOOL_FIELDS = ('power', 'mute', 'freeze', 'blank')
DEFAULTS = {
    'ac': {'temp': TEMP_DEFAULT, 'mode': 'cool', 'fan': 'auto'},
    'tv': {'volume': 15, 'channel': 1, 'input': 'TV', 'mute': 0},
    'projector': {'volume': 10, 'input': 'HDMI 1', 'freeze': 0, 'blank': 0},
}


class MissingKey(Exception):
    """Thiết bị chưa học nút cần cho thao tác."""

    def __init__(self, key):
        super().__init__(key)
        self.key = key
        self.label = KEY_LABELS.get(key, key)


class BadAction(ValueError):
    pass


def slug(name):
    return re.sub(r'[^a-z0-9]+', '', name.lower())


def controls():
    """Danh mục cho giao diện (GET /api/controls)."""
    return {'modes': [{'id': m, 'label': l} for m, l in MODES], 'fans': [{'id': f, 'label': l} for f, l in FANS],
            'inputs': INPUTS, 'wizard_keys': WIZARD_KEYS, 'key_labels': KEY_LABELS,
            'temp_min': TEMP_MIN, 'temp_max': TEMP_MAX}


# ---------- trạng thái ----------
def fresh_state(type_):
    st = {f: None for f in STATE_FIELDS}
    st['power'] = 0
    st.update(DEFAULTS.get(type_, {}))
    return st


def complete(row, type_):
    """Dòng device_state (có thể thiếu/NULL sau nâng cấp) → trạng thái đủ giá trị mặc định của loại thiết bị."""
    st = fresh_state(type_)
    for f in STATE_FIELDS:
        if row and row.get(f) is not None:
            st[f] = row[f]
    return st


def public(st):
    return {f: (bool(st[f]) if f in BOOL_FIELDS and st[f] is not None else st[f]) for f in STATE_FIELDS}


def validate_patch(body, type_):
    """Kiểm tra dữ liệu chỉnh trạng thái bằng tay. Trả dict cột → giá trị (đã chuẩn hóa), ném BadAction."""
    out = {}
    for f, v in body.items():
        if f not in STATE_FIELDS:
            continue
        if f in BOOL_FIELDS:
            if not isinstance(v, bool):
                raise BadAction('%s phải là true/false' % f)
            out[f] = int(v)
        elif f == 'temp':
            if not _int(v) or not TEMP_MIN <= v <= TEMP_MAX:
                raise BadAction('Nhiệt độ từ %d đến %d °C' % (TEMP_MIN, TEMP_MAX))
            out[f] = v
        elif f == 'mode':
            if v not in MODE_IDS:
                raise BadAction('Chế độ không hợp lệ')
            out[f] = v
        elif f == 'fan':
            if v not in FAN_IDS:
                raise BadAction('Tốc độ gió không hợp lệ')
            out[f] = v
        elif f == 'volume':
            if not _int(v) or not 0 <= v <= 100:
                raise BadAction('Âm lượng từ 0 đến 100')
            out[f] = v
        elif f == 'channel':
            if not _int(v) or not 1 <= v <= 9999:
                raise BadAction('Kênh từ 1 đến 9999')
            out[f] = v
        elif f == 'input':
            if v not in INPUTS.get(type_, []):
                raise BadAction('Nguồn vào không hợp lệ')
            out[f] = v
    return out


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _next(lst, cur):
    return lst[(lst.index(cur) + 1) % len(lst)] if cur in lst else lst[0]


def direct_temp(key):
    """'temp_24' → 24 (mã trạng thái điều hòa), ngược lại None."""
    m = re.fullmatch(r'temp_(\d{2})', key or '')
    return int(m.group(1)) if m and TEMP_MIN <= int(m.group(1)) <= TEMP_MAX else None


def key_effect(key, st, type_):
    """Trạng thái thay đổi thế nào sau khi phát thành công một nút (dùng cho lệnh phát từng nút: /api/send, `ir phat`)."""
    p = {}
    if key == 'power':
        return {'power': 0 if st['power'] else 1}
    if key in ('power_on', 'power_off'):
        return {'power': 1 if key == 'power_on' else 0}
    if type_ == 'ac':
        if direct_temp(key) is not None:
            p['temp'] = direct_temp(key)
        elif key in ('temp_up', 'temp_down'):
            p['temp'] = _clamp((st['temp'] or TEMP_DEFAULT) + (1 if key == 'temp_up' else -1), TEMP_MIN, TEMP_MAX)
        elif key == 'mode':
            p['mode'] = _next(MODE_IDS, st['mode'])
        elif key == 'fan_speed':
            p['fan'] = _next(FAN_IDS, st['fan'])
        elif key.startswith('mode_') and key[5:] in MODE_IDS:
            p['mode'] = key[5:]
        elif key.startswith('fan_') and key[4:] in FAN_IDS:
            p['fan'] = key[4:]
    if type_ in ('tv', 'projector'):
        inputs = INPUTS[type_]
        if key in ('vol_up', 'vol_down'):
            p['volume'] = _clamp((st['volume'] or 0) + (1 if key == 'vol_up' else -1), 0, 100)
        elif key == 'source':
            p['input'] = _next(inputs, st['input'])
        elif key.startswith('src_'):
            hit = [i for i in inputs if slug(i) == key[4:]]
            if hit:
                p['input'] = hit[0]
    if type_ == 'tv':
        if key in ('ch_up', 'ch_down'):
            p['channel'] = max(1, (st['channel'] or 1) + (1 if key == 'ch_up' else -1))
        elif key == 'mute':
            p['mute'] = 0 if st['mute'] else 1
    if type_ == 'projector' and key in ('freeze', 'blank'):
        p[key] = 0 if st[key] else 1
    if type_ in ('ac', 'tv', 'projector'):
        p['power'] = 1        # điều chỉnh được nghĩa là thiết bị đang bật
    return p


# ---------- lập kế hoạch một thao tác ----------
class Plan:
    """steps = [(key, patch_sau_khi_phát_thành_công)]. Không có bước nào = đã đúng trạng thái, không cần phát."""

    def __init__(self, label, steps=None):
        self.label = label
        self.steps = steps or []

    def add(self, key, patch):
        self.steps.append((key, patch))


STATE_KEY = 'ac_state'   # bước phát "mã trạng thái" do ac_codec dựng (không phải một nút đã học)


def plan_state(st, action, value=None, power_on=False, force=False):
    """Điều hòa dựng được mã theo trạng thái (ac_codec): một thao tác = MỘT lần phát mang toàn bộ trạng thái đích.
    Trả Plan (một bước STATE_KEY, hoặc không bước nào nếu đã đúng trạng thái), hoặc None với action 'key'
    (bấm một nút đã học thì phát đúng nút đó như thường).
    force: vẫn phát dù trạng thái ước tính đã đúng (lệnh nói: lần trước có thể không tới máy; mã tuyệt đối nên vô hại)."""
    if action == 'key':
        return None
    if action == 'power':
        if value not in ('on', 'off', 'toggle'):
            raise BadAction('value phải là on, off hoặc toggle')
        target = (0 if st['power'] else 1) if value == 'toggle' else (1 if value == 'on' else 0)
        label, patch = ('Bật' if target else 'Tắt'), {'power': target}
    elif action == 'temp':
        if not _int(value):
            raise BadAction('Nhiệt độ phải là số')
        v = _clamp(value, TEMP_MIN, TEMP_MAX)
        label, patch = 'Đặt %d°C' % v, {'temp': v}
    elif action in ('mode', 'fan'):
        ids = MODE_IDS if action == 'mode' else FAN_IDS
        if value not in ids:
            raise BadAction('Giá trị không hợp lệ')
        label = 'Chế độ %s' % MODE_LABEL[value] if action == 'mode' else 'Gió %s' % FAN_LABEL[value].lower()
        patch = {action: value}
    else:
        raise BadAction('Thao tác này không dùng cho loại thiết bị này')
    if power_on:
        patch['power'] = 1
    if not force and all(st.get(k) == v for k, v in patch.items()):
        return Plan(label)
    return Plan(label, [(STATE_KEY, patch)])


def plan(device, st, keys, action, value=None, power_on=False):
    """Trả Plan, ném MissingKey (chưa học nút cần thiết) hoặc BadAction (dữ liệu sai / sai loại thiết bị).

    device: dòng devices; st: trạng thái hiện tại (complete()); keys: tập mã nút đã học của thiết bị.
    action: power | temp | mode | fan | volume | channel | input | mute | freeze | blank | key
    power_on: thao tác điều chỉnh mà thiết bị đang tắt thì bật trước (vd câu "bật điều hòa 24 độ")."""
    t = device['type']

    def need(*cands):
        for k in cands:
            if k in keys:
                return k
        raise MissingKey(cands[-1])

    def only(*types):
        if t not in types:
            raise BadAction('Thao tác này không dùng cho loại thiết bị này')

    if action == 'power':
        if value not in ('on', 'off', 'toggle'):
            raise BadAction('value phải là on, off hoặc toggle')
        target = (0 if st['power'] else 1) if value == 'toggle' else (1 if value == 'on' else 0)
        k = need('power_on' if target else 'power_off', 'power')
        return Plan('Bật' if target else 'Tắt', [(k, {'power': target})])

    p = None
    if action == 'temp':
        only('ac')
        if not _int(value):
            raise BadAction('Nhiệt độ phải là số')
        v, cur = _clamp(value, TEMP_MIN, TEMP_MAX), st['temp'] or TEMP_DEFAULT
        p = Plan('Đặt %d°C' % v)
        direct = 'temp_%d' % v
        if direct in keys:                   # mã trạng thái: một lần phát, đã kèm bật nguồn
            if v != cur or not st['power']:
                p.add(direct, {'temp': v, 'power': 1})
            return p
        if v != cur:
            rel = 'temp_up' if v > cur else 'temp_down'
            if rel not in keys and any(direct_temp(k) is not None for k in keys):
                raise MissingKey(direct)     # thiết bị học theo nhiệt độ cố định: mời học đúng nhiệt độ này
            k = need(rel)
            step = 1 if v > cur else -1
            for x in range(cur + step, v + step, step):
                p.add(k, {'temp': x, 'power': 1})
    elif action in ('mode', 'fan'):
        only('ac')
        ids, labels, cycle = (MODE_IDS, MODE_LABEL, 'mode') if action == 'mode' else (FAN_IDS, FAN_LABEL, 'fan_speed')
        if value not in ids:
            raise BadAction('Giá trị không hợp lệ')
        p = Plan(('Chế độ %s' if action == 'mode' else 'Gió %s') % (labels[value] if action == 'mode' else labels[value].lower()))
        cur = st[action] if st[action] in ids else ids[0]
        if value != cur:
            direct = '%s_%s' % (action, value)
            if direct in keys:
                p.add(direct, {action: value, 'power': 1})
            else:
                k = need(cycle)
                i = ids.index(cur)
                while ids[i] != value:
                    i = (i + 1) % len(ids)
                    p.add(k, {action: ids[i], 'power': 1})
    elif action == 'volume':
        only('tv', 'projector')
        if not _int(value):
            raise BadAction('Âm lượng phải là số')
        v, cur = _clamp(value, 0, 100), st['volume'] or 0
        p = Plan('Âm lượng %d' % v)
        if v != cur:
            if abs(v - cur) > MAX_STEPS:
                raise BadAction('Mỗi lần chỉnh tối đa %d nấc âm lượng' % MAX_STEPS)
            k = need('vol_up' if v > cur else 'vol_down')
            step = 1 if v > cur else -1
            for x in range(cur + step, v + step, step):
                p.add(k, {'volume': x, 'power': 1})
    elif action == 'channel':
        only('tv')
        if not _int(value) or not 1 <= value <= 9999:
            raise BadAction('Kênh từ 1 đến 9999')
        cur = st['channel'] or 1
        p = Plan('Kênh %d' % value)
        if value != cur:
            digits = ['num_%s' % d for d in str(value)]
            if abs(value - cur) > 1 and all(d in keys for d in digits):
                for i, d in enumerate(digits):
                    p.add(d, {'channel': value, 'power': 1} if i == len(digits) - 1 else {'power': 1})
            else:
                if abs(value - cur) > MAX_STEPS:
                    raise MissingKey('num_%s' % str(value)[0])
                k = need('ch_up' if value > cur else 'ch_down')
                step = 1 if value > cur else -1
                for x in range(cur + step, value + step, step):
                    p.add(k, {'channel': x, 'power': 1})
    elif action == 'input':
        only('tv', 'projector')
        inputs = INPUTS[t]
        if value not in inputs:
            raise BadAction('Nguồn vào không hợp lệ')
        p = Plan('Nguồn vào %s' % value)
        cur = st['input'] if st['input'] in inputs else inputs[0]
        if value != cur:
            direct = 'src_' + slug(value)
            if direct in keys:
                p.add(direct, {'input': value, 'power': 1})
            else:
                k = need('source')
                i = inputs.index(cur)
                while inputs[i] != value:
                    i = (i + 1) % len(inputs)
                    p.add(k, {'input': inputs[i], 'power': 1})
    elif action in ('mute', 'freeze', 'blank'):
        only('tv') if action == 'mute' else only('projector')
        if value not in (True, False, 'toggle'):
            raise BadAction('value phải là true, false hoặc toggle')
        target = (0 if st[action] else 1) if value == 'toggle' else int(value)
        names = {'mute': ('Tắt tiếng', 'Bật tiếng'), 'freeze': ('Dừng hình', 'Bỏ dừng hình'),
                 'blank': ('Tắt hình tạm thời', 'Hiện hình lại')}[action]
        p = Plan(names[0] if target else names[1])
        if target != (st[action] or 0):
            p.add(need(action), {action: target, 'power': 1})
    elif action == 'key':
        if not isinstance(value, str) or value not in keys:
            raise MissingKey(value if isinstance(value, str) else 'power')
        if value in NAV_LABELS:
            label = NAV_LABELS[value]
        elif value in KEY_LABELS:
            label = KEY_LABELS[value]
        else:
            label = None          # nút tự học: hub ghép tên nút
        return Plan(label, [(value, key_effect(value, st, t))])
    else:
        raise BadAction('Thao tác không hợp lệ')

    if power_on and not st['power'] and p.steps:
        p.steps.insert(0, (need('power_on', 'power'), {'power': 1}))
    elif power_on and not st['power']:
        p.steps.append((need('power_on', 'power'), {'power': 1}))
    return p
