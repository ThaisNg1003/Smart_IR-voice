"""Mắt thu qua lirc (driver nhân gpio-ir), chuẩn hóa một lần bấm, phát tại Pi (gpio-ir-tx) — không cần phần cứng."""
import os
import struct
import time

import pytest

from irhub import ir_decode, ir_frames
from irhub.ir_receiver import LIRC_PULSE, LIRC_SPACE, LIRC_TIMEOUT, LircReceiver, MessageBuilder
from irhub.ir_sender import LocalSender, build_message, plan_writes, pulses_for

NEC = ir_decode.encode('NEC', ir_decode.nec_value(0x04, 0x02))          # LG TV, tăng âm lượng
REPEAT = [9000, 2250, 560]


def ac_two_part():
    a = [3500, 1750] + [430, 1300, 430, 430] * 10 + [430]
    b = [3500, 1750] + [430, 430, 430, 1300] * 30 + [430]
    return a + [29000] + b


def events(raw, lead=500000):
    out = struct.pack('I', (LIRC_SPACE << 24) | lead)
    for i, v in enumerate(raw):
        out += struct.pack('I', ((LIRC_SPACE if i % 2 else LIRC_PULSE) << 24) | v)
    return out + struct.pack('I', (LIRC_TIMEOUT << 24) | 125000)


# ---------- chuẩn hóa ----------
def test_nec_with_repeat_codes_keeps_one_frame():
    raw = NEC + [40000] + REPEAT + [96000] + REPEAT
    assert ir_frames.normalize(raw) == NEC
    assert ir_decode.decode(ir_frames.normalize(raw))['protocol'] == 'NEC'


def test_identical_frames_keep_one():
    sony = ir_decode.encode('SONY', ir_decode.sony_value(1, 18), 12)
    assert ir_frames.normalize(sony + [25000] + sony + [25000] + sony) == sony


def test_ac_two_parts_kept_whole():
    raw = ac_two_part()
    assert ir_frames.normalize(raw) == raw


def test_noise_is_dropped():
    assert ir_frames.normalize([560, 560, 560]) is None
    assert ir_frames.normalize([]) is None


def test_message_builder_end_gap():
    mb = MessageBuilder(end_gap_us=50000)
    for i, v in enumerate(NEC):
        assert mb.feed(LIRC_SPACE if i % 2 else LIRC_PULSE, v) is None
    assert mb.feed(LIRC_SPACE, 40000) is None            # 40 ms < 50 ms: chưa hết lần bấm (mã lặp sắp tới)
    for i, v in enumerate(REPEAT):
        mb.feed(LIRC_SPACE if i % 2 else LIRC_PULSE, v)
    got = mb.feed(LIRC_SPACE, 60000)
    assert got == NEC + [40000] + REPEAT


# ---------- LircReceiver đọc thiết bị (giả lập bằng pipe) ----------
@pytest.fixture
def pipe_rx(monkeypatch):
    r, w = os.pipe()
    monkeypatch.setattr(os, 'open', lambda *a, **k: os.dup(r))
    rx = LircReceiver('/dev/lirc-test')
    frames = []
    rx.on_frame = frames.append
    yield rx, w, frames
    rx.close()
    os.close(r)
    os.close(w)


def _wait(frames, n, t=2.0):
    end = time.time() + t
    while len(frames) < n and time.time() < end:
        time.sleep(0.02)
    return frames


def test_receiver_emits_normalized_frames(pipe_rx):
    rx, w, frames = pipe_rx
    os.write(w, events(NEC + [40000] + REPEAT))
    assert _wait(frames, 1) == [NEC]
    os.write(w, events(ac_two_part()))
    assert _wait(frames, 2)[1] == ac_two_part()
    assert rx.healthy()


def test_receiver_idle_flushes_partial(pipe_rx):
    rx, w, frames = pipe_rx
    data = events(NEC)[:-4]                 # không có sự kiện TIMEOUT: luồng tự chốt sau 0,2 s im lặng
    os.write(w, data)
    assert _wait(frames, 1) == [NEC]


# ---------- phát tại Pi ----------
def test_plan_writes_limits():
    part = [3500, 1750] + [430, 430] * 300 + [430]           # 603 giá trị, ~263 ms
    writes = plan_writes(part + [30000] + part)
    assert [len(v) for v, _ in writes] == [603, 603] and writes[0][1] == 30000
    for v, _ in writes:
        assert len(v) % 2 == 1 and len(v) <= 1023 and sum(v) < 500000
    with pytest.raises(ValueError):
        plan_writes([3500, 1750] + [430, 1300] * 600 + [430])   # 1 khung quá 1024 giá trị


def test_sony_sent_three_times():
    raw, khz, frames, gap = pulses_for({'type': 'protocol', 'protocol': 'SONY', 'value': '0x090', 'bits': 12})
    assert khz == 40 and frames == 3
    msg = build_message(raw, frames, gap)
    assert len(msg) == 3 * len(raw) + 2


def test_local_sender_writes_uint32(tmp_path):
    dev = tmp_path / 'lirc-tx'
    dev.write_bytes(b'')
    tx = LocalSender(str(dev))
    assert tx.send({'type': 'protocol', 'protocol': 'NEC', 'value': '0x20DF40BF', 'bits': 32}) == {'ok': True}
    data = dev.read_bytes()
    assert list(struct.unpack('%dI' % (len(data) // 4), data)) == NEC
    assert tx.send({'type': 'protocol', 'protocol': 'XYZ', 'value': '0x1', 'bits': 8})['ok'] is False
