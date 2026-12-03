"""Dịch vụ nghe: micro ESP32-S3 qua WebSocket, nhận dạng, MQTT. Không cần ESP thật hay sherpa (bộ nhận dạng giả)."""
import array
import json
import threading
import time
import types

import pytest

import voice_service as vs
from irhub.config import Config


def tone(level):
    return array.array('h', [level, -level] * (vs.FRAME_BYTES // 4)).tobytes()


QUIET, LOUD = tone(50), tone(3000)


def cfg(**kw):
    base = dict(MQTT_PREFIX='irhub', VOICE_LEVEL=400)
    base.update(kw)
    return type('C', (Config,), base)


class Client:
    def __init__(self):
        self.out = []

    def publish(self, topic, payload, qos=0, retain=False):
        self.out.append((topic, json.loads(payload), retain))

    def subscribe(self, *a):
        pass


class Echo:
    """Bộ nhận dạng giả."""

    def __init__(self, text='bật điều hòa'):
        self.text, self.n = text, 0

    def transcribe(self, frames):
        self.n = sum(1 for _ in frames)
        return self.text


def wait_for(fn, timeout=5):
    end = time.time() + timeout
    while time.time() < end and not fn():
        time.sleep(0.02)
    return fn()


def results(c):
    return [x[1] for x in c.out if x[0].endswith('/result')]


def test_loudness_ignores_dc_offset():
    assert vs.loudness(array.array('h', [5000] * 1600).tobytes()) == 0


def test_mqtt_config():
    svc = vs.Service(cfg(), Client(), Echo())
    msg = lambda sub, body=b'{}': types.SimpleNamespace(topic='irhub/voice/' + sub, payload=body, retain=True)  # noqa: E731
    svc.on_message(None, None, msg('config', b'{"enabled": false, "sensitivity": "high"}'))
    assert svc.enabled is False and svc.factor == 0.7
    svc.on_message(None, None, msg('config', b'hong'))          # không được ném lỗi


def test_missing_model_is_reported(tmp_path):
    with pytest.raises(IOError, match='install_voice'):
        vs.open_recognizer(cfg(SHERPA_MODEL=str(tmp_path)))


def test_speech_recognised_after_release():
    c = Client()
    svc = vs.Service(cfg(), c, Echo())
    assert svc.begin_remote('esp')
    assert not svc.begin_remote('esp-2')                       # đang nghe câu khác
    svc.finish_remote(b''.join([QUIET] * 3 + [LOUD] * 10 + [QUIET] * 3))
    assert wait_for(lambda: results(c)) and results(c) == [{'text': 'bật điều hòa'}]
    assert c.out[0] == ('irhub/voice/listening', {}, False)
    assert wait_for(lambda: not svc._busy.locked())


@pytest.mark.parametrize('pcm', [b''.join([LOUD] * 2), b''.join([QUIET] * 10)])
def test_tap_or_silence_is_no_speech(pcm):
    c = Client()
    svc = vs.Service(cfg(), c, Echo())
    assert svc.begin_remote('esp')
    svc.finish_remote(pcm)
    assert wait_for(lambda: results(c)) and results(c) == [{'text': '', 'error': 'no_speech'}]


def test_disabled_or_no_model_ignores_speech():
    c = Client()
    svc = vs.Service(cfg(), c, Echo())
    svc.enabled = False
    assert not svc.begin_remote('esp')
    assert not vs.Service(cfg(), c, None).begin_remote('esp')
    assert c.out == []


# ---------- micro di động ESP32-S3 qua WebSocket (firmware Edge Node) ----------
def edge_service(text='bật điều hòa', recognizer=True):
    c = Client()
    svc = vs.Service(cfg(), c, Echo(text) if recognizer else None)
    svc.edge = vs.EdgeServer(svc, 0)
    from websockets.sync.server import serve
    svc.edge.server = serve(svc.edge.handle, '127.0.0.1', 0)
    threading.Thread(target=svc.edge.server.serve_forever, daemon=True).start()
    port = svc.edge.server.socket.getsockname()[1]
    return svc, c, 'ws://127.0.0.1:%d/' % port


def speak(ws, frames):
    for f in frames:
        for i in range(0, len(f), 320):            # gói 10 ms như ESP gửi
            ws.send(f[i:i + 320])


def test_esp32_push_to_talk_is_recognised_on_pi():
    from websockets.sync.client import connect
    svc, c, url = edge_service()
    try:
        svc.refresh()
        assert c.out == [('irhub/voice/status', {'online': False}, True)]   # chưa có micro nối tới
        with connect(url, subprotocols=['arduino']) as ws:
            # nối là báo sẵn sàng (chờ chính tin MQTT: refresh() đổi svc.online trước khi gửi tin)
            assert wait_for(lambda: c.out[-1] == ('irhub/voice/status', {'online': True}, True))
            ws.send('START')
            speak(ws, [QUIET] * 3 + [LOUD] * 10 + [QUIET] * 3)     # nhấn giữ, nói, thả
            ws.send('STOP')
            assert wait_for(lambda: results(c))
            assert results(c) == [{'text': 'bật điều hòa'}]
            assert ('irhub/voice/listening', {}, False) in c.out
            ws.send('START')
            ws.send('STOP')                                        # chạm nút rất nhanh: không có tiếng
            assert wait_for(lambda: len(results(c)) == 2)
            assert results(c)[1] == {'text': '', 'error': 'no_speech'}
            speak(ws, [QUIET] * 6)                                 # thiếu START/STOP: im 1 giây là hết câu
            assert wait_for(lambda: len(results(c)) == 3)
            assert results(c)[2] == {'text': '', 'error': 'no_speech'}
        # ESP mất kết nối: không còn sẵn sàng
        assert wait_for(lambda: c.out[-1] == ('irhub/voice/status', {'online': False}, True))
    finally:
        svc.edge.server.shutdown()


def test_esp32_gets_text_or_error_back():
    """Như tài liệu firmware Edge Node: mỗi lượt nói Pi trả đúng một tin TEXT:<câu> hoặc ERR:… để in ra Serial."""
    from websockets.sync.client import connect
    svc, c, url = edge_service()
    try:
        with connect(url, subprotocols=['arduino']) as ws:
            assert wait_for(lambda: svc.online)
            ws.send('START')
            speak(ws, [QUIET] * 3 + [LOUD] * 10 + [QUIET] * 3)
            ws.send('STOP')
            assert ws.recv(timeout=5) == 'TEXT:bật điều hòa'
            ws.send('START')
            ws.send('STOP')                                        # chạm nút: dưới 0,3 s
            assert ws.recv(timeout=5) == 'ERR:too_short'
            ws.send('START')
            speak(ws, [QUIET] * 6)                                 # đủ dài nhưng không có tiếng
            ws.send('STOP')
            assert ws.recv(timeout=5) == 'ERR:empty'
    finally:
        svc.edge.server.shutdown()


def test_esp32_without_model_is_not_ready():
    from websockets.sync.client import connect
    svc, c, url = edge_service(recognizer=False)
    try:
        with connect(url):
            assert wait_for(lambda: svc.edge.online())
            svc.refresh()
            assert svc.online is False
    finally:
        svc.edge.server.shutdown()


def test_pcm_frames_resample_and_gain():
    one_s = array.array('h', [1000, -1000] * 4000).tobytes()       # 8000 mẫu
    assert len(vs.pcm_frames(one_s, 8000)) == 10                     # 8 kHz → 16 kHz: 1 giây = 10 khung
    loud = vs.pcm_frames(array.array('h', [1000, -1000] * 800).tobytes(), 16000, 4.0)
    assert vs.loudness(loud[0]) == 4000
