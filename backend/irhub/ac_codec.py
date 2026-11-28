"""Dựng mã điều hòa theo trạng thái, từ một mã đã học làm mẫu.

Remote điều hòa gửi TOÀN BỘ trạng thái (nguồn, chế độ, nhiệt độ, gió…) trong mỗi lần bấm, nên mã học được của
nút "Nhiệt độ +" thật ra là "đặt đúng một nhiệt độ", và nút Nguồn học được là "bật" hoặc "tắt" cố định.
Với giao thức đã biết cấu trúc, bộ trung tâm lấy một mã đã học bất kỳ của thiết bị làm mẫu, đổi các bit trạng thái,
tính lại checksum rồi phát: một thao tác = một lần phát, đúng trạng thái đích, không cần học từng nút.

Hiện hỗ trợ: Panasonic (khung 1: 8 byte cố định 02 20 E0 04 00 00 00 06; khung 2: 19 byte, bắt đầu 02 20 E0 04).
  Khung 2, byte 5: chế độ (4 bit cao: 0 tự động, 2 hút ẩm, 3 làm mát, 4 sưởi, 6 quạt) · bit 3 luôn 1 · bit 0 nguồn
  byte 6: nhiệt độ << 1 (16–30) · byte 8: gió (4 bit cao: 3 nhẹ nhất … 7 mạnh nhất, A tự động) | đảo gió (4 bit thấp)
  byte 18: tổng byte 0–17, lấy 8 bit thấp. Bit truyền LSB trước. Đã kiểm với remote thật (21/11/2026).
"""
import json

FRAME_GAP_US = 5000          # khoảng lặng dài hơn → sang khung mới
BIT_SPLIT_US = 800           # space dài hơn = bit 1 (Panasonic: 0 ≈ 430 µs, 1 ≈ 1300 µs)


def _split(raw):
    """[(vị trí bắt đầu, khung)] tách theo khoảng lặng dài."""
    out, start = [], 0
    for i, v in enumerate(raw):
        if i % 2 == 1 and v > FRAME_GAP_US:
            out.append((start, raw[start:i]))
            start = i + 1
    out.append((start, raw[start:]))
    return out


def _bytes(frame):
    """Khung [mark đầu, space đầu, (mark, space)…, mark cuối] → (danh sách byte LSB trước, số bit). None nếu lẻ byte."""
    body = frame[2:-1]
    bits = [1 if s > BIT_SPLIT_US else 0 for s in body[1::2]]
    if len(bits) % 8:
        return None
    return [sum(bits[i + j] << j for j in range(8)) for i in range(0, len(bits), 8)]


def _median(vals):
    vals = sorted(vals)
    return vals[len(vals) // 2] if vals else 0


class PanasonicAC:
    name = 'Panasonic'
    khz = 37                 # sóng mang Panasonic 36,7 kHz; mắt thu băng hẹp của dàn lạnh kém nhạy nếu phát 38 kHz
    SIG = [0x02, 0x20, 0xE0, 0x04]
    MODES = {'cool': 3, 'heat': 4, 'dry': 2, 'fan': 6}
    FANS = {'auto': 0xA, '1': 0x3, '2': 0x5, '3': 0x7}
    # Thời gian CHUẨN của giao thức (µs, như IRremoteESP8266). Mã phát ra dựng lại từ byte với các số này, không chép
    # số đo của mắt thu (mắt thu làm lệch mỗi xung vài chục µs).
    HDR_MARK, HDR_SPACE, BIT_MARK, ONE_SPACE, ZERO_SPACE, SECTION_GAP = 3456, 1728, 432, 1296, 432, 10000

    def __init__(self, raw, start, data):
        self.raw, self.start, self.data = raw, start, data
        self.f1 = _bytes(raw[:start - 1]) or [0x02, 0x20, 0xE0, 0x04, 0x00, 0x00, 0x00, 0x06]
        body = raw[start + 2:start + 2 + 2 * len(data) * 8]
        marks, spaces = body[0::2], body[1::2]
        self.mark = _median(marks)
        self.one = _median([s for s in spaces if s > BIT_SPLIT_US])
        self.zero = _median([s for s in spaces if s <= BIT_SPLIT_US])

    @classmethod
    def detect(cls, raw):
        frames = _split(raw)
        if len(frames) != 2:
            return None
        start, f2 = frames[1]
        data = _bytes(f2)
        if not data or len(data) != 19 or data[:4] != cls.SIG or sum(data[:18]) & 0xFF != data[18]:
            return None
        return cls(raw, start, data)

    @staticmethod
    def checksum(data):
        return sum(data[:18]) & 0xFF

    def state_bytes(self, st):
        b = list(self.data)
        temp = max(16, min(30, int(st.get('temp') or 25)))
        b[5] = (self.MODES.get(st.get('mode'), 3) << 4) | (b[5] & 0x0E) | (1 if st.get('power') else 0)
        b[6] = (b[6] & 0xC1) | (temp << 1)
        b[8] = (self.FANS.get(st.get('fan'), 0xA) << 4) | (b[8] & 0x0F)
        b[18] = self.checksum(b)
        return b

    @classmethod
    def encode(cls, f1, f2):
        """Hai khung byte → mảng xung RAW với thời gian chuẩn (bit gửi LSB trước)."""
        def frame(data):
            out = [cls.HDR_MARK, cls.HDR_SPACE]
            for byte in data:
                for j in range(8):
                    out += [cls.BIT_MARK, cls.ONE_SPACE if byte >> j & 1 else cls.ZERO_SPACE]
            return out + [cls.BIT_MARK]
        return frame(f1) + [cls.SECTION_GAP] + frame(f2)

    def canonical(self):
        """Mã đã học, dựng lại sạch nhiễu (cùng byte, thời gian chuẩn)."""
        return self.encode(self.f1, self.data)

    def build(self, st):
        """Trạng thái {power, temp, mode, fan} → mảng xung RAW (khung 1 của mẫu + khung 2 mang trạng thái)."""
        return self.encode(self.f1, self.state_bytes(st))


CODECS = (PanasonicAC,)
PREFERRED_KEYS = ('power', 'power_on', 'power_off')


def detect(raw):
    for codec in CODECS:
        t = codec.detect(raw)
        if t:
            return t
    return None


def template_for(commands):
    """commands: {key: dòng commands} của một điều hòa → mẫu dựng mã (ưu tiên nút Nguồn), hoặc None."""
    keys = [k for k in PREFERRED_KEYS if k in commands] + [k for k in commands if k not in PREFERRED_KEYS]
    for k in keys:
        c = commands[k]
        if c['kind'] != 'raw':
            continue
        raw = c['raw'] if isinstance(c['raw'], list) else json.loads(c['raw'] or '[]')
        t = detect(raw)
        if t:
            return t
    return None
