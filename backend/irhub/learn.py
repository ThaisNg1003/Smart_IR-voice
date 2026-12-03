"""Học mã IR: thu nhiều lần từ mắt thu trên Pi, so sánh, nhận dạng giao thức hoặc lưu RAW.

Hai đích của một phiên học:
  target = 'command': học cho một nút đã biết (thiết bị + key), người dùng phát thử rồi lưu thành nút;
  target = 'capture': chưa biết là nút gì (lệnh `ir hoc`, trang Hộp chờ) → tự lưu vào Hộp chờ khi thu xong.
Thu xong, cả hai đích đều được so với các nút đã lưu (duplicates) và tra thư viện mã (goi_y).
"""
import threading
import time
import uuid

from . import ir_decode, ir_library
from .ma_chuan import code_key


class LearnSession:
    def __init__(self, device, key, captures, timeout_s, target='command', name=None, source='web'):
        self.id = 's' + uuid.uuid4().hex[:10]
        self.device = device
        self.key = key
        self.target = target          # 'command' | 'capture'
        self.name = name
        self.source = source
        self.capture = None           # dòng Hộp chờ vừa lưu (target = 'capture')
        self.duplicates = None
        self.code_key = None
        self.captures = captures
        self.timeout_s = timeout_s
        self.started = time.time()
        self.frames = []
        self.state = 'waiting'        # waiting | done | mismatch | timeout | cancelled
        self.match_pct = None
        self.decoded = None
        self.raw = None

    def expired(self):
        return time.time() - self.started > self.timeout_s

    def public(self):
        if self.state == 'waiting' and self.expired():
            self.state = 'timeout'
        out = {'session': self.id, 'state': self.state, 'count': len(self.frames), 'captures': self.captures}
        if self.state in ('done', 'mismatch'):
            out['match_pct'] = self.match_pct
        if self.state == 'done':
            out['decoded'] = self.decoded
            out['raw_len'] = len(self.raw)
            out['carrier_khz'] = 38   # mắt thu đã lọc sóng mang; giả định 38 kHz phổ biến
            out['duplicates'] = self.duplicates
            out['code_key'] = self.code_key
            out['goi_y'] = ir_library.suggest(dict(self.decoded, kind='protocol') if self.decoded else self.code_key)
            if self.target == 'capture':
                out['capture'] = self.capture
        return out


class ReceiverBusy(Exception):
    """Một người khác đang học mã (phiên đang chờ tín hiệu và chưa hết giờ)."""


class LearnManager:
    """Mỗi lúc chỉ một phiên học (một mắt thu). Phiên đang chờ tín hiệu thì báo bận, trừ khi force=True."""

    def __init__(self, hub):
        self.hub = hub
        self.session = None
        self._lock = threading.Lock()
        if hub.receiver:
            hub.receiver.on_frame = self._on_frame

    def start(self, device, key, force=False, target='command', name=None, source='web'):
        if not self.hub.receiver:
            raise RuntimeError('ir_receiver')
        cfg = self.hub.cfg
        with self._lock:
            old = self.session
            if old and old.state == 'waiting' and not old.expired() and not force:
                raise ReceiverBusy()
            if old:
                old.state = 'cancelled'
            s = LearnSession(device, key, cfg.LEARN_CAPTURES, cfg.LEARN_TIMEOUT_S, target, name, source)
            self.session = s
        hint = {'device_id': device['id'], 'type': device['type'], 'key': key} if device else {'name': name}
        self.hub.receiver.arm(hint)
        return s

    def get(self, sid):
        s = self.session
        return s if s and s.id == sid else None

    def cancel(self, sid):
        with self._lock:
            if self.session and self.session.id == sid:
                self.session.state = 'cancelled'
                self.session = None

    def _on_frame(self, frame):
        with self._lock:
            s = self.session
            if not s or s.state != 'waiting':
                return
            if s.expired():          # tín hiệu đến sau khi hết giờ không được tính
                s.state = 'timeout'
                return
            s.frames.append(frame)
            if len(s.frames) < s.captures:
                return
            pct, avg = ir_decode.compare_frames(s.frames)
            s.match_pct = pct
            # Đa số các lần bấm phải giống hệt nhau. Điều hòa gửi cả trạng thái: bấm Nhiệt độ + 3 lần = 3 mã khác nhau
            # (khớp theo vị trí vẫn > 95 %) → báo không khớp thay vì lưu một mã trộn lẫn.
            if pct < self.hub.cfg.LEARN_MIN_MATCH or 2 * len(ir_decode.agreeing_frames(s.frames)) <= len(s.frames):
                s.state = 'mismatch'
                return
            s.raw = avg
            s.decoded = ir_decode.decode(avg)
            s.code_key = code_key(self._as_command(s))
            s.state = 'done'
            if s.target == 'command':
                try:
                    s.duplicates = self.hub.captures.duplicates(s.code_key, s.raw, skip_command=(s.device['id'], s.key))
                except Exception as e:
                    print('[Học mã] Không so được với nút cũ:', e)
            if s.target == 'capture':
                try:
                    s.capture, s.duplicates = self.hub.captures.add(self._as_command(s), s.name, s.source, s.match_pct)
                except Exception as e:        # lỗi CSDL: báo như thu thất bại thay vì làm chết luồng mắt thu
                    print('[Hộp chờ] Không lưu được tín hiệu:', e)
                    s.state = 'error'

    @staticmethod
    def _as_command(s):
        if s.decoded:
            return dict(s.decoded, kind='protocol', raw=s.raw, carrier_khz=40 if s.decoded['protocol'] == 'SONY' else 38)
        return {'kind': 'raw', 'raw': s.raw, 'carrier_khz': 38}

    def test(self, s):
        """Phát thử qua bộ phát của thiết bị (gán riêng hoặc của phòng)."""
        slave = self.hub.slave_for_device(s.device)
        return self.hub.deliver(slave, self.hub.ir_payload(self._as_command(s)))

    def save(self, s, label, replace=False):
        """Trả (command_id, None) hoặc (None, 'exists' | 'label_exists')."""
        cid, why = self.hub.captures.upsert_command(s.device['id'], s.key, label, self._as_command(s), s.match_pct, replace)
        if cid:
            with self._lock:
                if self.session is s:
                    self.session = None
        return cid, why
