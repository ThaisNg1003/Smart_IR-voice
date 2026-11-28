"""Mắt thu IR nối vào GPIO của Raspberry Pi (VS1838B / HX1838B / TSOP).

LircReceiver: đọc thiết bị /dev/lirc* do driver nhân Linux `gpio-ir` tạo ra
    (dòng `dtoverlay=gpio-ir,gpio_pin=17` trong /boot/firmware/config.txt).
    Gom xung tới khi im IR_END_GAP_MS (mặc định 50 ms), chuẩn hóa (ir_frames.normalize) rồi gửi cho on_frame(frame).
SimReceiver dùng khi IRHUB_SIMULATE=1: tự sinh 3 lần thu sau khi bắt đầu học mã.
"""
import hashlib
import os
import random
import select
import struct
import threading
import time

from . import ir_decode, ir_frames, lirc_dev

MIN_FRAME = 6   # bỏ khung quá ngắn (nhiễu, mã lặp NEC khi giữ nút)

# Loại sự kiện trong chế độ MODE2 của LIRC: 8 bit cao = loại, 24 bit thấp = thời gian (µs)
LIRC_SPACE, LIRC_PULSE, LIRC_FREQUENCY, LIRC_TIMEOUT, LIRC_OVERFLOW = 0, 1, 2, 3, 4
LIRC_SET_REC_MODE = 0x40046912
LIRC_MODE_MODE2 = 0x00000004


class MessageBuilder:
    """Gom sự kiện (loại, thời gian) thành một lần bấm: [mark, space, …, mark] (µs)."""

    def __init__(self, end_gap_us=50000, max_len=2048):
        self.end_gap_us = end_gap_us
        self.max_len = max_len
        self.raw = []

    def feed(self, kind, duration):
        """Đưa vào 1 sự kiện. Trả mảng xung khi vừa hết một lần bấm, ngược lại None."""
        if kind == LIRC_PULSE:
            if len(self.raw) % 2 == 1:            # 2 mark liền nhau → cộng dồn
                self.raw[-1] += duration
            elif len(self.raw) < self.max_len:
                self.raw.append(duration)
            return None
        if kind == LIRC_SPACE:
            if not self.raw:                       # space trước mark đầu tiên: bỏ
                return None
            if duration >= self.end_gap_us:
                return self.finish()
            if len(self.raw) % 2 == 0:             # 2 space liền nhau → cộng dồn
                self.raw[-1] += duration
            elif len(self.raw) < self.max_len:
                self.raw.append(duration)
            return None
        if kind in (LIRC_TIMEOUT, LIRC_OVERFLOW):
            return self.finish()
        return None

    def finish(self):
        raw, self.raw = self.raw, []
        if raw and len(raw) % 2 == 0:
            raw = raw[:-1]
        return raw or None


class LircReceiver:
    """Đọc /dev/lirc* của mắt thu trong một luồng nền; mỗi lần bấm đã chuẩn hóa → on_frame(frame)."""

    def __init__(self, device='', end_gap_ms=50, max_len=2048):
        self.device = lirc_dev.find_rx(device)
        if not self.device:
            raise RuntimeError('Không thấy thiết bị thu /dev/lirc. Thêm dòng dtoverlay=gpio-ir,gpio_pin=17 '
                               'vào /boot/firmware/config.txt rồi khởi động lại Pi.')
        self.on_frame = None
        self.builder = MessageBuilder(end_gap_ms * 1000, max_len)
        self.fd = os.open(self.device, os.O_RDONLY | os.O_NONBLOCK)
        try:
            import fcntl
            fcntl.ioctl(self.fd, LIRC_SET_REC_MODE, struct.pack('I', LIRC_MODE_MODE2))
        except (ImportError, OSError):
            pass                                   # thường đã ở chế độ MODE2 sẵn
        self._alive = True
        self._buf = b''
        self._thread = threading.Thread(target=self._loop, name='lirc-rx', daemon=True)
        self._thread.start()

    def _emit(self, raw):
        frame = ir_frames.normalize(raw) if raw else None
        if frame and len(frame) >= MIN_FRAME and self.on_frame:
            try:
                self.on_frame(frame)
            except Exception as e:                 # lỗi phía học mã không được làm chết luồng đọc
                print('[IR] Lỗi khi xử lý tín hiệu:', e)

    def feed_bytes(self, data):
        """Xử lý byte đọc từ thiết bị (tách riêng để kiểm thử bằng pipe)."""
        self._buf += data
        while len(self._buf) >= 4:
            (value,) = struct.unpack('I', self._buf[:4])
            self._buf = self._buf[4:]
            done = self.builder.feed(value >> 24, value & 0x00FFFFFF)
            if done:
                self._emit(done)

    def _loop(self):
        while self._alive:
            try:
                ready, _, _ = select.select([self.fd], [], [], 0.2)
                if ready:
                    data = os.read(self.fd, 4096)
                    if data:
                        self.feed_bytes(data)
                else:                              # im 0,2 s → chốt lần bấm đang dở
                    self._emit(self.builder.finish())
            except (OSError, ValueError) as e:
                if self._alive:
                    print('[IR] Mất thiết bị thu %s: %s' % (self.device, e))
                self._alive = False

    def arm(self, hint=None):
        self.builder.finish()                      # bỏ tín hiệu dở dang trước khi học
        self._buf = b''

    def healthy(self):
        return self._alive and self._thread.is_alive()

    def close(self):
        self._alive = False
        try:
            os.close(self.fd)
        except OSError:
            pass


def open_receiver(cfg):
    """Mở mắt thu. Ném lỗi nếu không mở được (hub sẽ chạy tiếp, chỉ không học được mã)."""
    return LircReceiver(cfg.IR_RX_DEVICE, cfg.IR_END_GAP_MS)


class SimReceiver:
    """Giả lập người dùng bấm nút 3 lần. mode: 'ok' | 'mismatch' | 'timeout'."""

    def __init__(self):
        self.on_frame = None
        self.mode = 'ok'
        self._token = 0

    def healthy(self):
        return True

    def arm(self, hint=None):
        self._token += 1
        token, hint, mode = self._token, hint or {}, self.mode
        if mode == 'timeout':
            return
        base = self._frame_for(hint)

        def run():
            time.sleep(1.0)
            for i in range(3):
                if token != self._token:
                    return
                frame = [max(100, v + random.randint(-40, 40)) for v in base]
                if mode == 'mismatch' and i == 2:
                    frame = [v * (2 if j % 7 == 0 else 1) for j, v in enumerate(frame)]
                if self.on_frame:
                    self.on_frame(frame)
                time.sleep(1.1)

        threading.Thread(target=run, daemon=True).start()

    @staticmethod
    def _frame_for(hint):
        seed = int(hashlib.md5(('%s/%s' % (hint.get('device_id'), hint.get('key'))).encode()).hexdigest()[:6], 16)
        t = hint.get('type')
        if t in ('tv',):
            return ir_decode.encode_32('SAMSUNG', ir_decode.samsung_value(0x07, seed & 0xFF))
        if t in ('projector', 'other'):
            return ir_decode.encode_32('NEC', ir_decode.nec_value(0x30, seed & 0xFF))
        # Điều hòa, quạt: khung dài không theo NEC → lưu RAW
        rnd = random.Random(seed)
        d = [3500, 1750]
        for _ in range(64):
            d += [430, 1300 if rnd.random() < 0.5 else 430]
        d.append(430)
        return d
