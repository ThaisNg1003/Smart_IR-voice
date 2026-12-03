"""Thư viện mã IR có sẵn: từ một mã thu được nhận ra hãng và nút, rồi sinh mã cho các nút còn lại của hãng đó.

Dùng ở hai chỗ:
  - suggest(): gợi ý thiết bị và nút khi gán một tín hiệu (Hộp chờ, học mã).
  - fill_plan(): tín hiệu vừa lưu khớp một nút trong thư viện → captures.fill_from_library() điền các nút còn thiếu
    của thiết bị. Khóa nút là khóa chuẩn (actions.KEY_LABELS) nên giọng nói và bảng điều khiển dùng được ngay.

MÃ LẤY TỪ ĐÂU (để nút được điền là nút thật, không đoán):
  - Địa chỉ (hãng, dòng máy) lấy từ CHÍNH tín hiệu remote thật vừa học: mã được điền có đúng byte địa chỉ đó.
  - Số lệnh của từng nút lấy từ hai cơ sở dữ liệu mã IR công khai, đều thu từ remote thật, tải ngày 28/11/2026:
      [A] probonopd/irdb      https://github.com/probonopd/irdb (thư mục codes/<Hãng>/<Loại>/<địa chỉ>,<phụ>.csv)
      [B] Lucaslhm/Flipper-IRDB https://github.com/Lucaslhm/Flipper-IRDB (thư mục TVs/, Projectors/)
    Một nút chỉ được đưa vào khi: số lệnh có trong [A] cho đúng chức năng đó, VÀ là số lệnh được [B] ghi nhiều nhất cho
    chức năng đó (hơn hẳn số đứng thứ hai), VÀ không trùng số lệnh với nút khác. Nút chỉ một nguồn có hoặc hai nguồn
    lệch nhau thì bỏ. Họ mã mà hai nguồn chỉ khớp dưới 5 nút cũng bỏ (Hitachi TV, Optoma, Acer, Dell…).
  - Chỉ áp dụng cho giao thức Pi phát chuẩn được: NEC (cả NEC mở rộng), SAMSUNG 32 bit, SONY 12/15 bit. Mã RAW không
    so được với thư viện. Điều hòa gửi cả trạng thái trong một khung dài nên không tra theo bảng này; điều hòa
    Panasonic đã có ac_codec dựng mọi trạng thái từ một mã đã học.
Mã đúng theo hãng nhưng một vài dòng máy riêng có thể khác: nút được điền vẫn nên bấm thử một lần.
"""
from .actions import KEY_LABELS
from .ir_decode import make

# Họ mã → (hãng, loại thiết bị, {khóa nút chuẩn: số lệnh}).
# Họ: ('NEC', địa chỉ, byte địa chỉ thứ hai) · ('SAMSUNG', địa chỉ) · ('SONY12' | 'SONY15', địa chỉ).
FAMILIES = {
    # Tivi LG (NEC 0x04; tivi Vizio dùng chung bảng này). Ví dụ Âm lượng + = 0x20DF40BF
    ('NEC', 4, 251): ('LG', 'tv', {
        'power': 8, 'vol_up': 2, 'vol_down': 3, 'mute': 9, 'ch_up': 0, 'ch_down': 1, 'source': 11, 'up': 64, 'down': 65,
        'left': 7, 'right': 6, 'ok': 68, 'back': 40, 'num_0': 16, 'num_1': 17, 'num_2': 18, 'num_3': 19, 'num_4': 20,
        'num_5': 21, 'num_6': 22, 'num_7': 23, 'num_8': 24, 'num_9': 25}),
    # Tivi Samsung (SAMSUNG 32 bit, địa chỉ 0x07). Ví dụ Nguồn = 0xE0E040BF
    ('SAMSUNG', 7): ('Samsung', 'tv', {
        'power': 2, 'vol_up': 7, 'vol_down': 11, 'mute': 15, 'ch_up': 18, 'ch_down': 16, 'source': 1, 'up': 96, 'down': 97,
        'left': 101, 'right': 98, 'ok': 104, 'back': 88, 'num_0': 17, 'num_1': 4, 'num_2': 5, 'num_3': 6, 'num_4': 8,
        'num_5': 9, 'num_6': 10, 'num_7': 12, 'num_8': 13, 'num_9': 14}),
    # Tivi Sony (SONY 12 bit, địa chỉ 1)
    ('SONY12', 1): ('Sony', 'tv', {
        'power': 21, 'power_off': 47, 'vol_up': 18, 'vol_down': 19, 'mute': 20, 'ch_up': 16, 'ch_down': 17, 'source': 37,
        'up': 116, 'down': 117, 'left': 52, 'right': 51, 'ok': 101, 'freeze': 92, 'num_0': 9, 'num_1': 0, 'num_2': 1,
        'num_3': 2, 'num_4': 3, 'num_5': 4, 'num_6': 5, 'num_7': 6, 'num_8': 7, 'num_9': 8}),
    # Tivi Toshiba (NEC 0x40)
    ('NEC', 64, 191): ('Toshiba', 'tv', {
        'power': 18, 'vol_up': 26, 'vol_down': 30, 'mute': 16, 'ch_up': 27, 'ch_down': 31, 'num_0': 0, 'num_1': 1,
        'num_2': 2, 'num_3': 3, 'num_4': 4, 'num_5': 5, 'num_6': 6, 'num_7': 7, 'num_8': 8, 'num_9': 9}),
    # Tivi Sanyo (NEC 0x38)
    ('NEC', 56, 199): ('Sanyo', 'tv', {
        'power': 18, 'vol_up': 14, 'vol_down': 15, 'mute': 24, 'ch_up': 10, 'ch_down': 11, 'source': 19, 'num_0': 0,
        'num_1': 1, 'num_2': 2, 'num_3': 3, 'num_4': 4, 'num_5': 5, 'num_6': 6, 'num_7': 7, 'num_8': 8, 'num_9': 9}),
    # Máy chiếu Epson (NEC mở rộng 0x83 0x55). Ví dụ Nguồn = 0xC1AA09F6
    ('NEC', 131, 85): ('Epson', 'projector', {
        'power': 144, 'vol_up': 152, 'vol_down': 153, 'source': 140, 'up': 176, 'down': 178, 'left': 179, 'right': 177,
        'ok': 133, 'freeze': 146, 'blank': 147}),
    # Máy chiếu InFocus (NEC mở rộng 0x87 0x4E)
    ('NEC', 135, 78): ('InFocus', 'projector', {
        'power': 23, 'vol_up': 8, 'source': 16, 'up': 19, 'down': 20, 'ok': 50, 'freeze': 14}),
    # Máy chiếu Sony (SONY 15 bit, địa chỉ 0x54): có Bật / Tắt riêng, không có nút Nguồn luân phiên chung
    ('SONY15', 84): ('Sony', 'projector', {
        'power_on': 46, 'power_off': 47, 'vol_up': 18, 'vol_down': 19, 'source': 87, 'up': 53, 'down': 54, 'left': 52,
        'right': 51, 'ok': 90, 'blank': 36}),
}

TYPE_LABEL = {'tv': 'Tivi', 'ac': 'Điều hòa', 'fan': 'Quạt', 'projector': 'Máy chiếu'}


def _rev8(b):
    return int('{:08b}'.format(b & 0xFF)[::-1], 2)


def _num(v):
    try:
        return int(str(v), 0)
    except (TypeError, ValueError):
        return None


def identify(c):
    """Một mã → (họ, số lệnh) hoặc None. c: dòng lệnh / tín hiệu (dict có protocol, value, bits, address, command)
    hoặc mã chuẩn code_key ('NEC/4/2'; với NEC thì coi như NEC chuẩn vì code_key không giữ byte địa chỉ thứ hai)."""
    if isinstance(c, str):
        parts = c.split('/')
        if len(parts) != 3 or parts[0] == 'RAW':
            return None
        a, n = _num(parts[1]), _num(parts[2])
        if a is None or n is None:
            return None
        if parts[0] == 'NEC':
            return ('NEC', a, ~a & 0xFF), n
        return (parts[0], a), n
    if not c or c.get('kind') == 'raw' or not c.get('protocol'):
        return None
    p, v = c['protocol'], _num(c.get('value'))
    if p in ('NEC', 'SAMSUNG') and v is not None and (c.get('bits') or 32) == 32:
        a, s, n, nn = (_rev8(b) for b in v.to_bytes(4, 'big'))
        if n ^ nn != 0xFF or (p == 'SAMSUNG' and a != s):
            return None                         # không phải dạng lệnh + bù chuẩn: bộ sinh mã không dựng lại được
        return (('NEC', a, s), n) if p == 'NEC' else (('SAMSUNG', a), n)
    if p == 'SONY' and c.get('bits') in (12, 15):
        a, n = _num(c.get('address')), _num(c.get('command'))
        if a is not None and n is not None:
            return ('SONY%d' % c['bits'], a), n
    return None


def family(c):
    """Họ mã của một lệnh (để biết hai mã có cùng một điều khiển không), hoặc None."""
    r = identify(c)
    return r[0] if r else None


def _label(key):
    return KEY_LABELS.get(key, key)


def suggest(c):
    """Mã (dict hoặc code_key) → {brand, type, type_label, key, label, text}, hoặc None nếu hãng không có trong thư viện."""
    r = identify(c)
    entry = FAMILIES.get(r[0]) if r else None
    if not entry:
        return None
    brand, typ, buttons = entry
    key = next((k for k, n in buttons.items() if n == r[1]), None)
    label = _label(key) if key else None
    out = {'brand': brand, 'type': typ, 'type_label': TYPE_LABEL.get(typ, typ), 'key': key, 'label': label}
    out['text'] = '%s %s · %s' % (out['type_label'], brand, label) if label else '%s %s · nút chưa có trong thư viện' % (out['type_label'], brand)
    return out


def command(fam, cmd_no):
    """Dòng lệnh (như kết quả học mã) cho số lệnh cmd_no của họ fam, phát được qua Pi lẫn ESP8266."""
    if fam[0] == 'NEC':
        return dict(make('NEC', fam[1], cmd_no, sub=fam[2]), kind='protocol', carrier_khz=38)
    if fam[0] == 'SAMSUNG':
        return dict(make('SAMSUNG', fam[1], cmd_no), kind='protocol', carrier_khz=38)
    return dict(make('SONY', fam[1], cmd_no, int(fam[0][4:])), kind='protocol', carrier_khz=40)


def fill_plan(c):
    """Mã khớp ĐÚNG một nút trong thư viện → {brand, type, type_label, family, buttons: [{key, label, cmd}]}, ngược
    lại None. Đúng hãng mà số lệnh lạ thì không điền: cùng địa chỉ có thể là dòng máy khác."""
    s = suggest(c)
    if not s or not s['key']:
        return None
    fam = identify(c)[0]
    buttons = [{'key': k, 'label': _label(k), 'cmd': command(fam, n)} for k, n in FAMILIES[fam][2].items()]
    return dict(brand=s['brand'], type=s['type'], type_label=s['type_label'], family=fam, buttons=buttons)
