import queue
import threading
import time
import uuid

import pytest

from irhub.voice import fold


def act(hub, text, prefer=None):
    """(id thiết bị, thao tác, giá trị) mà câu được hiểu thành, hoặc None."""
    dev, a, _ = hub.voice.understand(text, prefer)
    return (dev['id'], a['action'], a.get('value')) if dev and a else None


@pytest.mark.parametrize('text,expected', [
    ('bật quạt điều hòa phòng ngủ', (3, 'power', 'on')),     # "quạt điều hòa" là thiết bị Quạt, không phải Điều hòa
    ('tắt điều hòa phòng ngủ', (4, 'power', 'off')),
    ('bật tivi phòng khách', (2, 'power', 'on')),
    ('bat tivi phong khach', (2, 'power', 'on')),            # không dấu
    ('TĂNG ÂM LƯỢNG TIVI', (2, 'volume', 18)),                # mặc định 15, mỗi lần nói tăng 3 nấc
    ('Điều hoà phòng khách tăng nhiệt độ', (1, 'temp', 26)),  # "hoà" kiểu dấu cũ; mặc định 25°C
    ('điều hòa phòng khách 24 độ', (1, 'temp', 24)),
    ('điều hòa phòng khách chế độ sưởi', (1, 'mode', 'heat')),
    ('điều hòa phòng khách hút ẩm', (1, 'mode', 'dry')),
    ('điều hòa phòng khách gió mạnh', (1, 'fan', '3')),
    ('tắt tiếng tivi', (2, 'mute', True)),
    ('bật tiếng tivi', (2, 'mute', False)),
    ('tivi chuyển kênh 5', (2, 'channel', 5)),
    ('kênh tiếp ti vi', (2, 'channel', 2)),
    ('tivi nguồn vào hdmi 2', (2, 'input', 'HDMI 2')),
    ('âm lượng tivi 30', (2, 'volume', 30)),
    ('mở netflix', (2, 'key', 'custom_1')),                   # tên nút tự học, không cần nói tên thiết bị
    ('đảo gió', (3, 'key', 'swing')),
    ('bật quạt', (3, 'power', 'on')),
    ('tắt máy chiếu phòng họp', (5, 'power', 'off')),
    ('máy chiếu dừng hình', (5, 'freeze', True)),
    ('máy chiếu tắt hình', (5, 'blank', True)),               # không bị hiểu thành "tắt" (nguồn)
])
def test_understood(hub, text, expected):
    assert act(hub, text) == expected


@pytest.mark.parametrize('text', [
    'bật điều hòa',          # hai điều hòa, không nói phòng, chưa đặt phòng mặc định
    'hát một bài đi',
    'bật tivi phòng ngủ',    # phòng ngủ không có tivi: không được bật nhầm tivi phòng khách
    'batman',                # "bat" phải đúng ranh giới từ
    'mở cái kia lên',
])
def test_not_understood(hub, text):
    dev, a, msg = hub.voice.understand(text)
    assert not (dev and a) and msg


def test_room_without_that_device_is_explained(hub):
    assert hub.voice.understand('bật tivi phòng ngủ')[2] == 'Phòng ngủ không có tivi.'


def test_default_room(hub, client):
    client.post('/api/voice', json={'default_room_id': 2})
    assert act(hub, 'bật điều hòa') == (4, 'power', 'on')


def test_prefer_device_open_on_screen(hub):
    assert act(hub, 'bật điều hòa', prefer=4) == (4, 'power', 'on')


def test_same_type_devices_told_apart_by_learned_button(hub, client):
    d = client.post('/api/devices', json={'room_id': 2, 'type': 'other', 'name': 'Quạt trần'}).get_json()
    hub.captures.upsert_command(d['id'], 'custom_1', 'Đèn quạt', {'kind': 'protocol', 'protocol': 'NEC', 'value': '0x1', 'bits': 32})
    assert act(hub, 'bật đèn quạt') == (d['id'], 'key', 'custom_1')
    assert 'đầy đủ tên thiết bị' in hub.voice.understand('bật quạt')[2]      # hai quạt cùng phòng ngủ


def test_device_known_but_action_unknown(hub):
    dev, a, msg = hub.voice.understand('tivi phòng khách ơi')
    assert dev['id'] == 2 and a is None and 'chưa rõ thao tác' in msg


def test_fold():
    assert fold('  Điều-HOÀ   phòng Khách! ') == 'dieu hoa phong khach'


def test_typed_command_sends_and_logs(hub, client):
    r = client.post('/api/voice/text', json={'text': 'Điều hòa phòng khách 22 độ', 'source': 'typed'}).get_json()
    assert r['ok'] and r['label'] == 'Đặt 22°C' and r['msg'] == 'Đã phát lệnh IR: Đặt 22°C → Điều hòa'
    h = client.get('/api/history').get_json()[0]
    # thiết bị đang tắt: bật trước (1 lần Nguồn) rồi 3 lần Nhiệt độ −
    assert (h['label'], h['source'], h['status'], h['presses'], h['text']) == ('Đặt 22°C', 'typed', 'ok', 4, 'Điều hòa phòng khách 22 độ')
    st = client.get('/api/devices/1').get_json()['state']
    assert st['power'] is True and st['temp'] == 22


def test_result_carries_intent_and_entities(hub, client):
    """Kết quả có {intent, entities} theo nlu/entity_extractor.py, giống JSON trong báo cáo mô hình NLU."""
    r = client.post('/api/voice/text', json={'text': 'Điều hòa phòng khách 22 độ', 'source': 'typed'}).get_json()
    assert r['intent'] == 'SET_VALUE'
    assert r['entities'] == {'device': 'AC', 'location': 'phòng_khách', 'param': 'temperature', 'value': 22}
    r = hub.voice.handle_text('tat dieu hoa sau ba gio ruoi', 'typed')       # không dấu: bóc trên câu đã thêm dấu
    assert r['entities'] == {'device': 'AC', 'param': 'timer', 'value': 210}
    r = hub.voice.handle_text('hát một bài đi', 'typed')                     # không hiểu: vẫn trả entities (rỗng)
    assert r['ok'] is False and r['entities'] == {}


def test_entity_error_does_not_break_command(hub, client, monkeypatch):
    from irhub.nlu import entities

    def boom(*_):
        raise ValueError('hỏng')
    monkeypatch.setattr(entities, 'extract_entities', boom)
    r = client.post('/api/voice/text', json={'text': 'bật tivi phòng khách'}).get_json()
    assert r['ok'] is True and r['entities'] == {}


def test_missing_button_is_reported(hub, client):
    r = client.post('/api/voice/text', json={'text': 'điều hòa phòng ngủ 24 độ', 'source': 'voice'}).get_json()
    assert r['ok'] is False and 'chưa học nút' in r['msg']


def test_not_understood_is_logged(hub, client):
    ev = hub.voice.handle_text('hát một bài đi')
    assert ev['ok'] is False
    h = client.get('/api/history').get_json()[0]
    assert (h['status'], h['text'], h['source']) == ('not_understood', 'hát một bài đi', 'voice')
    client.post('/api/voice/text', json={'text': 'abc xyz', 'source': 'typed'})
    assert client.get('/api/history?filter=typed').get_json()[0]['status'] == 'not_understood'


def test_disabled_voice_ignored_only_for_module(hub, client):
    client.post('/api/voice', json={'enabled': False})
    assert hub.voice.handle_text('bật tivi phòng khách', from_module=True) is None
    assert client.post('/api/voice/text', json={'text': 'bật tivi phòng khách'}).get_json()['ok'] is True


def test_voice_text_validation(client):
    assert client.post('/api/voice/text', json={'text': '  '}).status_code == 400


class LoopTransport:
    """Mô phỏng paho-mqtt: MỘT luồng mạng vừa chuyển câu nói tới voice.on_message, vừa nhận ACK.
    Nếu on_message chặn luồng này trong lúc chờ ACK thì ACK không bao giờ tới (lỗi cũ)."""

    def __init__(self, hub):
        self.hub = hub
        self.inbox = queue.Queue()
        self.pending = {}
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            kind, data = self.inbox.get()
            if kind == 'voice':
                self.hub.voice.on_message('result', data)
            elif kind == 'ack' and data['req'] in self.pending:
                self.pending[data['req']].set()

    def send(self, slave_id, ir, timeout):
        req, ev = uuid.uuid4().hex, threading.Event()
        self.pending[req] = ev
        self.inbox.put(('ack', {'req': req}))     # ESP8266 trả ACK ngay, đi qua luồng mạng
        return {'req': req, 'ok': True} if ev.wait(timeout) else None

    def publish(self, *a, **k):
        pass

    def healthy(self):
        return True


def test_voice_from_mqtt_thread_gets_ack(hub, client):
    hub.cfg.ACK_TIMEOUT_S = 1.0
    hub.transport = LoopTransport(hub)
    hub.transport.inbox.put(('voice', {'text': 'bật tivi phòng khách'}))
    deadline = time.time() + 5
    while time.time() < deadline:
        hist = client.get('/api/history').get_json()
        if hist and hist[0]['source'] == 'voice':
            break
        time.sleep(0.05)
    assert hist[0]['status'] == 'ok', 'lệnh giọng nói phải nhận được ACK, không bị timeout'


# ---------- không phát bừa: số tương đối, phủ định, hẹn giờ, số ngoài khoảng ----------
@pytest.mark.parametrize('text,expected', [
    ('giảm nhiệt độ điều hòa phòng khách 1 độ', 24),          # trước đây: đặt 1 → kẹp thành 16°C
    ('tăng điều hòa phòng khách thêm 2 độ', 27),
    ('tăng nhiệt độ điều hòa phòng khách lên 3 độ', 28),
    ('hạ điều hòa phòng khách 2 độ', 23),
    ('giảm điều hòa phòng khách xuống 22 độ', 22),            # số trong 16–30 là mức cần đặt
    ('bật điều hòa phòng khách 25 gió mạnh', 25),             # "25 gió" không phải "25 giờ"
])
def test_temperature_relative_or_absolute(hub, text, expected):
    assert act(hub, text) == (1, 'temp', expected)


@pytest.mark.parametrize('text', [
    'đừng tắt điều hòa phòng khách', 'dung tat dieu hoa phong khach', 'đừng có bật tivi phòng khách',
    'không bật điều hòa phòng khách', 'không được tắt tivi phòng khách', 'không cần bật quạt',
    'hẹn giờ tắt điều hòa phòng khách', 'tắt điều hòa phòng khách lúc 22 giờ', 'tắt điều hòa phòng khách 30 giây nữa',
    'điều hòa phòng khách 45 độ', 'bật điều hòa phòng khách 5 độ',
])
def test_does_not_send_wrong_command(hub, text):
    assert act(hub, text) is None


def test_custom_timer_button_still_works(hub):
    hub.db.run("UPDATE commands SET label = 'Hẹn giờ' WHERE device_id = 2 AND key = 'custom_1'")
    assert act(hub, 'tivi hẹn giờ') == (2, 'key', 'custom_1')


@pytest.mark.parametrize('text,dev,value,minutes', [      # có thời gian: thành hẹn giờ, KHÔNG phát ngay
    ('tắt điều hòa phòng khách sau 30 phút', 1, 'off', 30), ('bật điều hòa phòng khách sau 30 phút', 1, 'on', 30),
    ('tắt tivi phòng khách sau 2 tiếng', 2, 'off', 120), ('tắt tivi phòng khách sau nửa tiếng', 2, 'off', 30),
    ('tắt điều hòa phòng khách 30p nữa', 1, 'off', 30),
])
def test_time_becomes_timer(hub, text, dev, value, minutes):
    d, a, _ = hub.voice.understand(text)
    assert (d['id'], a['action'], a['value'], a['minutes']) == (dev, 'timer', value, minutes)
