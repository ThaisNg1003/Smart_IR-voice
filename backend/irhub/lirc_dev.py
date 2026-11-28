"""Tìm thiết bị /dev/lirc* của mắt thu và của mắt phát trên Raspberry Pi.

Hai dòng trong /boot/firmware/config.txt tạo ra hai thiết bị:
    dtoverlay=gpio-ir,gpio_pin=17       → thu  (mắt thu VS1838B/HX1838B)
    dtoverlay=gpio-ir-tx,gpio_pin=18    → phát (module IR 360°)
Số 0/1 có thể đổi chỗ sau mỗi lần khởi động, nên ta hỏi "tính năng" của từng file để biết file nào thu,
file nào phát, thay vì ghi cứng /dev/lirc0.
"""
import glob
import os
import struct

try:
    import fcntl
except ImportError:          # Windows (chạy giả lập trên máy tính): không có lirc
    fcntl = None

LIRC_GET_FEATURES = 0x80046900
CAN_SEND_PULSE = 0x00000002          # phát được
CAN_SET_SEND_CARRIER = 0x00000100    # đặt được tần số sóng mang
CAN_SET_SEND_DUTY_CYCLE = 0x00000200
CAN_REC_MODE2 = 0x00040000           # thu được dạng xung thô


def get_features(path):
    """Số nguyên chứa các cờ tính năng của thiết bị, hoặc None nếu không hỏi được."""
    if fcntl is None:
        return None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        buf = fcntl.ioctl(fd, LIRC_GET_FEATURES, struct.pack('I', 0))
        return struct.unpack('I', buf)[0]
    except OSError:
        return None
    finally:
        os.close(fd)


def scan():
    """Liệt kê /dev/lirc*: [{path, rx, tx, access}]."""
    out = []
    for path in sorted(glob.glob('/dev/lirc*')):
        feats = get_features(path) or 0
        out.append({'path': path, 'rx': bool(feats & CAN_REC_MODE2), 'tx': bool(feats & CAN_SEND_PULSE),
                    'access': os.access(path, os.R_OK | os.W_OK)})
    return out


def find_rx(override=''):
    """Đường dẫn thiết bị thu (ưu tiên giá trị cấu hình IR_RX_DEVICE), hoặc None."""
    if override:
        return override
    return next((d['path'] for d in scan() if d['rx']), None)


def find_tx(override=''):
    """Đường dẫn thiết bị phát (ưu tiên giá trị cấu hình IR_TX_DEVICE), hoặc None."""
    if override:
        return override
    return next((d['path'] for d in scan() if d['tx']), None)
