"""Phát IR ngay trên Raspberry Pi qua module IR 360° (bộ phát ảo "pi-local").

Driver nhân Linux `gpio-ir-tx` (dòng `dtoverlay=gpio-ir-tx,gpio_pin=18`) tạo một thiết bị /dev/lirc*.
Ghi mảng thời gian (µs, kiểu uint32) vào đó là nhân tự tạo sóng mang 38 kHz và bật/tắt LED theo mảng.

Giới hạn của nhân cho MỖI lần ghi: tối đa 1024 giá trị, số giá trị phải LẺ (đầu và cuối là mark),
tổng thời gian dưới 500 ms. Mã dài hơn (điều hòa nhiều đoạn, Sony lặp 3 lần) được chia thành nhiều lần ghi,
chỉ cắt ở khoảng lặng giữa các khung, và chờ đúng khoảng lặng đó giữa hai lần ghi.

LocalSender trả kết quả giống ACK của ESP8266: {"ok": true} hoặc {"ok": false, "err": "..."}.
"""
import os
import struct
import time

from . import ir_decode, ir_frames, lirc_dev

LIRC_SET_SEND_CARRIER = 0x40046913
LIRC_SET_SEND_DUTY_CYCLE = 0x40046915
TX_MAX_VALUES = 1023
TX_MAX_US = 480000
DUTY_CYCLE = 50          # % thời gian LED sáng trong mỗi chu kỳ sóng mang; 50 % cho tia mạnh hơn 33 %, mắt thu vẫn nhận tốt


def pulses_for(ir):
    """Payload lệnh (giống bản gửi ESP8266) → (mảng xung, kHz, số lần lặp, khoảng lặng giữa các lần)."""
    if ir.get('type') == 'raw':
        raw = [int(v) for v in ir.get('data') or []]
        return raw, int(ir.get('freq') or 38), 1, 0
    protocol = ir.get('protocol')
    if protocol not in ir_decode.PROTOCOL_NAMES:
        raise ValueError('bad_payload')
    raw = ir_decode.encode(protocol, int(str(ir.get('value')), 16), ir.get('bits'))
    khz = 40 if protocol == 'SONY' else 37 if protocol == 'PANASONIC' else 38
    frames, gap = ir_frames.repeat_plan(raw, protocol)
    return raw, khz, frames, gap


def build_message(raw, frames=1, gap_us=0):
    raw = list(raw)
    if raw and len(raw) % 2 == 0:
        raw = raw[:-1]
    out = list(raw)
    for _ in range(max(1, frames) - 1):
        out += [gap_us] + raw
    return out


def plan_writes(message, max_values=TX_MAX_VALUES, max_us=TX_MAX_US):
    """Chia bản tin thành các lần ghi: [(giá trị, nghỉ_sau_µs)]. Chỉ cắt ở khoảng lặng giữa các khung."""
    frames, gaps = ir_frames.split_frames(message)
    if not frames:
        raise ValueError('empty')
    for f in frames:
        if len(f) > max_values or sum(f) > max_us:
            raise ValueError('frame_too_long')
    writes, cur = [], list(frames[0])
    for gap, f in zip(gaps, frames[1:]):
        if len(cur) + 1 + len(f) <= max_values and sum(cur) + gap + sum(f) <= max_us:
            cur += [gap] + f
        else:
            writes.append((cur, gap))
            cur = list(f)
    writes.append((cur, 0))
    return writes


class LocalSender:
    """Mở thiết bị phát mỗi lần gửi (đơn giản, không giữ file mở). Hub đã khóa để mỗi lúc chỉ một lệnh."""

    def __init__(self, device=''):
        self.device = lirc_dev.find_tx(device)
        if not self.device:
            raise RuntimeError('Không thấy thiết bị phát /dev/lirc. Thêm dòng dtoverlay=gpio-ir-tx,gpio_pin=18 '
                               'vào /boot/firmware/config.txt rồi khởi động lại Pi.')

    def healthy(self):
        return os.path.exists(self.device)

    def _ioctl(self, fd, req, value):
        try:
            import fcntl
            fcntl.ioctl(fd, req, struct.pack('I', value))
        except (ImportError, OSError):
            pass        # file thường (khi kiểm thử) hoặc driver không hỗ trợ: bỏ qua

    def send(self, ir):
        try:
            raw, khz, frames, gap = pulses_for(ir)
            writes = plan_writes(build_message(raw, frames, gap))
        except (TypeError, ValueError) as e:
            return {'ok': False, 'err': str(e) if str(e) in ('frame_too_long', 'empty') else 'bad_payload'}
        try:
            fd = os.open(self.device, os.O_WRONLY)
        except OSError as e:
            return {'ok': False, 'err': 'device: %s' % e.strerror}
        try:
            self._ioctl(fd, LIRC_SET_SEND_DUTY_CYCLE, DUTY_CYCLE)
            self._ioctl(fd, LIRC_SET_SEND_CARRIER, khz * 1000)
            for values, rest in writes:
                data = struct.pack('%dI' % len(values), *values)
                if os.write(fd, data) != len(data):       # nhân chờ phát xong mới trả về
                    return {'ok': False, 'err': 'short_write'}
                if rest:
                    time.sleep(rest / 1e6)
        except OSError as e:
            return {'ok': False, 'err': 'write: %s' % e.strerror}
        finally:
            os.close(fd)
        return {'ok': True}


class SimLocalSender:
    """Giả lập (IRHUB_SIMULATE=1): kiểm tra payload như bản thật rồi trả ACK sau ~0,1 s."""

    device = '(giả lập)'
    fail = False

    def healthy(self):
        return True

    def send(self, ir):
        try:
            raw, _, frames, gap = pulses_for(ir)
            plan_writes(build_message(raw, frames, gap))
        except (TypeError, ValueError) as e:
            return {'ok': False, 'err': str(e) or 'bad_payload'}
        time.sleep(0.05)
        return {'ok': not self.fail, 'err': None if not self.fail else 'sim'}


def open_sender(cfg):
    if cfg.SIMULATE:
        return SimLocalSender()
    return LocalSender(cfg.IR_TX_DEVICE)
