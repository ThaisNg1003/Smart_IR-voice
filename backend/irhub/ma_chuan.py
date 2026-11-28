"""Mã chuẩn (code_key): một tên duy nhất cho mỗi mã IR, dùng chung cho database, Hộp chờ, dò trùng,
thư viện mã (IRDB dùng cùng kiểu số thập phân) và nhật ký.

    NEC 0x20DF40BF (LG TV, tăng âm lượng)   → "NEC/4/2"
    SAMSUNG 0xE0E0E01F                      → "SAMSUNG/7/7"
    SONY 12 bit, thiết bị 1, lệnh 18         → "SONY12/1/18"
    PANASONIC 48 bit                         → "PANASONIC/16388/..."
    Không giải mã được                       → "RAW/<vân tay 8 hex>/<số giá trị>"   vd "RAW/8A3F01C2/583"

Hai lần thu cùng một nút RAW có thể lệch vân tay một chút, nên khi dò trùng mã RAW còn so thêm mảng xung
(ir_frames.same_frame), không chỉ so code_key.
"""


def fingerprint(raw):
    """Vân tay 32 bit (FNV-1a) từ việc so độ dài các khoảng cách nhau 2 vị trí, giống decodeHash của IRremoteESP8266."""
    h = 2166136261
    for i in range(len(raw) - 2):
        old, new = raw[i], raw[i + 2]
        v = 0 if new * 10 < old * 8 else 2 if old * 10 < new * 8 else 1
        h = ((h * 16777619) ^ v) & 0xFFFFFFFF
    return h


def _num(v):
    if v is None:
        return None
    try:
        return int(str(v), 0)
    except ValueError:
        return None


def code_key(cmd):
    """cmd: dict có kind/protocol/address/command/bits/raw (dòng commands, captures hoặc kết quả học)."""
    if cmd.get('kind') == 'protocol' and cmd.get('protocol'):
        p, a, c = cmd['protocol'], _num(cmd.get('address')), _num(cmd.get('command'))
        if p == 'SONY':
            p = 'SONY%d' % (cmd.get('bits') or 12)
        if a is not None and c is not None:
            return '%s/%d/%d' % (p, a, c)
        return '%s/%s' % (p, cmd.get('value'))
    raw = cmd.get('raw') or []
    if isinstance(raw, str):
        import json
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = []
    return 'RAW/%08X/%d' % (fingerprint(raw), len(raw))
