"""Thư viện mã IR có sẵn: từ mã chuẩn (code_key) nhận ra hãng và nút, rồi sinh mã cho các nút còn lại của hãng đó.

Dùng ở hai chỗ:
  - suggest(): gợi ý thiết bị và nút khi gán một tín hiệu (Hộp chờ, học mã).
  - fill_plan(): tín hiệu vừa lưu khớp một nút trong thư viện → captures.fill_from_library() điền các nút còn thiếu
    của thiết bị bằng mã sinh từ địa chỉ + lệnh của hãng (ir_decode.make). Khóa nút là khóa chuẩn (actions.KEY_LABELS)
    nên giọng nói và bảng điều khiển dùng được ngay, như nút học từ điều khiển gốc.

Chỉ áp dụng cho mã giao thức chuẩn (NEC, SAMSUNG, SONY): mã RAW không so được với thư viện. Điều hòa gửi cả trạng thái
(nhiệt độ, chế độ…) trong một khung dài nên không tra theo bảng này; điều hòa Panasonic đã có ac_codec dựng mọi trạng
thái từ một mã đã học.

Thêm hãng: một dòng trong BRANDS và bảng nút trong BUTTONS (khóa nút → số lệnh). Chỉ thêm mã đã kiểm chứng trên máy thật:
một mã sai sẽ được điền thành nút và phát nhầm.
"""
from .actions import KEY_LABELS
from .ir_decode import make

# (họ giao thức, địa chỉ) → (hãng, loại thiết bị). Họ = giao thức, riêng SONY kèm số bit (SONY12, SONY15, SONY20).
BRANDS = {
    ('NEC', 4): ('LG', 'tv'),
    ('SAMSUNG', 7): ('Samsung', 'tv'),
    ('SONY12', 1): ('Sony', 'tv'),
}

# (họ giao thức, địa chỉ) → {khóa nút chuẩn: số lệnh}
BUTTONS = {
    # LG TV (NEC, địa chỉ 0x04). Ví dụ Âm lượng + = 0x20DF40BF
    ('NEC', 4): {'power': 8, 'vol_up': 2, 'vol_down': 3, 'mute': 9, 'ch_up': 0, 'ch_down': 1, 'source': 11},
    # Samsung TV (SAMSUNG 32 bit, địa chỉ 0x07). Ví dụ Nguồn = 0xE0E040BF
    ('SAMSUNG', 7): {'power': 2, 'vol_up': 7, 'vol_down': 11, 'mute': 15, 'ch_up': 18, 'ch_down': 16, 'source': 1},
    # Sony TV (SONY 12 bit, địa chỉ 1)
    ('SONY12', 1): {'power': 21, 'vol_up': 18, 'vol_down': 19, 'mute': 20, 'ch_up': 16, 'ch_down': 17, 'source': 37},
}

TYPE_LABEL = {'tv': 'Tivi', 'ac': 'Điều hòa', 'fan': 'Quạt', 'projector': 'Máy chiếu'}


def parse(code_key):
    """'NEC/4/2' → (('NEC', 4), 2). Mã RAW hoặc hỏng → None."""
    parts = (code_key or '').split('/')
    if len(parts) != 3 or parts[0] == 'RAW':
        return None
    try:
        return (parts[0], int(parts[1])), int(parts[2])
    except ValueError:
        return None


def family(code_key):
    """Họ giao thức + địa chỉ của một mã (dùng để biết hai mã có cùng một điều khiển không). None nếu không có."""
    p = parse(code_key)
    return p[0] if p else None


def _label(key):
    return KEY_LABELS.get(key, key)


def suggest(code_key):
    """code_key → {brand, type, type_label, key, label, text} hoặc None nếu không có trong thư viện."""
    p = parse(code_key)
    brand = BRANDS.get(p[0]) if p else None
    if not brand:
        return None
    key = next((k for k, c in BUTTONS.get(p[0], {}).items() if c == p[1]), None)
    label = _label(key) if key else None
    out = {'brand': brand[0], 'type': brand[1], 'type_label': TYPE_LABEL.get(brand[1], brand[1]), 'key': key, 'label': label}
    out['text'] = '%s %s · %s' % (out['type_label'], out['brand'], label) if label else '%s %s · nút chưa có trong thư viện' % (out['type_label'], out['brand'])
    return out


def command(fam, cmd_no):
    """Dòng lệnh (như kết quả học mã) cho số lệnh cmd_no của họ fam, phát được qua Pi lẫn ESP8266."""
    name, address = fam
    if name.startswith('SONY'):
        c = make('SONY', address, cmd_no, int(name[4:]))
        return dict(c, kind='protocol', carrier_khz=40)
    return dict(make(name, address, cmd_no), kind='protocol', carrier_khz=38)


def fill_plan(code_key):
    """Mã khớp đúng một nút trong thư viện → {brand, type, type_label, family, buttons: [{key, label, cmd}]}, ngược lại None.
    Chỉ khớp hãng mà số lệnh lạ thì không điền: cùng địa chỉ có thể là máy khác cùng hãng (hoặc hãng khác)."""
    s = suggest(code_key)
    if not s or not s['key']:
        return None
    fam = parse(code_key)[0]
    buttons = [{'key': k, 'label': _label(k), 'cmd': command(fam, c)} for k, c in BUTTONS[fam].items()]
    return dict(brand=s['brand'], type=s['type'], type_label=s['type_label'], family=fam, buttons=buttons)
