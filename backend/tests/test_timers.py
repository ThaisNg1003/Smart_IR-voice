"""Hẹn giờ một lần, nút Nói trên web, chốt của đường MQTT."""
import sqlite3
import types

import pytest

from irhub import migrations, timers, transport


@pytest.fixture
def fast(hub):
    hub.cfg.ACTION_GAP_MS = 0
    hub.sent = []
    hub.deliver = lambda slave, ir: (hub.sent.append(ir), ('ok', 1))[1]
    return hub


def say(client, text):
    return client.post('/api/voice/text', json={'text': text, 'source': 'typed'}).get_json()


def test_timer_waits_then_fires_once(fast, client):
    fast.db.run('INSERT INTO device_state (device_id, power, updated_at) VALUES (2, 1, 0)')
    r = say(client, 'tắt tivi sau 30 phút')
    assert r['ok'] and 'Đã hẹn tắt Tivi' in r['msg'] and not fast.sent
    t, = client.get('/api/timers').get_json()
    assert (t['device_id'], t['action'], t['room_name'], t['source']) == (2, 'off', 'Phòng khách', 'typed')
    assert t['due_at'] - t['created_at'] == 30 * 60000
    fast.timers.tick(t['due_at'] - 1000)
    assert not fast.sent
    fast.timers.tick(t['due_at'] + 1000)
    assert len(fast.sent) == 1 and client.get('/api/timers').get_json() == []
    h = client.get('/api/history').get_json()[0]
    assert h['label'] == 'Tắt' and h['text'].startswith('Hẹn giờ: ')
    fast.timers.tick(t['due_at'] + 20000)
    assert len(fast.sent) == 1


def test_timer_too_late_is_dropped(fast, client):
    fast.db.run('INSERT INTO device_state (device_id, power, updated_at) VALUES (2, 1, 0)')
    say(client, 'tắt tivi sau 5 phút')
    t, = fast.timers.list()
    fast.timers.tick(t['due_at'] + timers.LATE_MS + 1000)
    assert not fast.sent and not fast.timers.list()


def test_toggle_only_device_already_in_state_is_not_toggled(fast, client):
    say(client, 'tắt tivi sau 5 phút')            # ước tính đang tắt, remote chỉ có nút Nguồn luân phiên
    fast.timers.tick(fast.timers.list()[0]['due_at'])
    assert not fast.sent and not fast.timers.list()


def test_turn_all_off_skips_devices_already_off(fast, client):
    fast.db.run('INSERT INTO device_state (device_id, power, updated_at) VALUES (2, 1, 0)')
    r = say(client, 'tắt hết thiết bị')
    assert r['ok'] and len(fast.sent) == 1
    assert fast.db.one('SELECT power FROM device_state WHERE device_id = 2')['power'] == 0


def test_cancel_from_web(fast, client):
    say(client, 'tắt tivi sau 5 phút')
    tid = client.get('/api/timers').get_json()[0]['id']
    assert client.delete('/api/timers/%d' % tid).status_code == 200
    assert client.delete('/api/timers/%d' % tid).status_code == 404
    assert client.get('/api/timers').get_json() == []


def test_cancel_by_voice(fast, client):
    say(client, 'tắt tivi sau 5 phút')
    say(client, 'bật máy chiếu sau 1 tiếng')
    r = say(client, 'hủy hẹn giờ')
    assert r['ok'] is False and len(fast.timers.list()) == 2          # hai cái: hỏi lại
    assert say(client, 'hủy hẹn giờ tivi')['msg'] == 'Đã hủy 1 hẹn giờ.'
    assert [t['device_id'] for t in fast.timers.list()] == [5]
    assert say(client, 'hủy hẹn giờ')['ok'] and not fast.timers.list()
    assert not fast.sent


def test_timer_needs_learned_power_key(fast, client):
    fast.db.run("DELETE FROM commands WHERE device_id = 2 AND key = 'power'")
    r = say(client, 'tắt tivi sau 5 phút')
    assert r['ok'] is False and 'chưa học nút' in r['msg'] and not fast.timers.list()


def test_timers_follow_device_delete(fast, client):
    say(client, 'tắt tivi sau 5 phút')
    assert client.delete('/api/devices/2').status_code < 400
    assert not fast.timers.list()


def test_one_bad_timer_does_not_block_the_next(fast, client):
    fast.db.run('INSERT INTO device_state (device_id, power, updated_at) VALUES (2, 1, 0)')
    say(client, 'tắt tivi sau 5 phút')
    say(client, 'bật máy chiếu sau 6 phút')
    fast.db.run("DELETE FROM commands WHERE device_id = 2 AND key = 'power'")
    fast.timers.tick(fast.timers.list()[1]['due_at'])
    assert len(fast.sent) == 1 and not fast.timers.list()


def test_upgrade_v7_to_v8_keeps_data(tmp_path):
    path = str(tmp_path / 'v7.db')
    migrations.migrate(path)
    c = sqlite3.connect(path)
    c.execute('DROP TABLE timers')
    c.execute("INSERT INTO rooms (name, created_at) VALUES ('Phòng ngủ', 1)")
    c.execute('PRAGMA user_version = 7')
    c.commit()
    c.close()
    assert migrations.migrate(path, log=lambda *_: None) == 8
    c = sqlite3.connect(path)
    assert c.execute('SELECT name FROM rooms').fetchall() == [('Phòng ngủ',)]
    assert c.execute('SELECT COUNT(*) FROM timers').fetchone() == (0,)
    c.close()
    assert list(tmp_path.glob('v7.db.bak-v7-*'))


def test_pi_listen_removed(client):
    """Micro duy nhất là ESP32-S3 (nhấn giữ nút trên ESP): web không còn lệnh bảo Pi nghe."""
    assert client.post('/api/voice/listen').status_code == 404


def test_voice_info_reports_model(hub, client):
    assert client.get('/api/voice').get_json()['nlu'] == 'ok'
    hub.cfg.VOICE_NLU = False
    assert client.get('/api/voice').get_json()['nlu'] == 'off'
    hub.voice.model = None
    assert client.get('/api/voice').get_json()['nlu'] == 'missing'


def test_empty_result_clears_listening_on_web(hub):
    out = []
    hub.events.publish = lambda kind, data: out.append((kind, data))
    hub.voice.on_message('result', {'text': '', 'error': 'no_speech'})
    kind, data = out[0]
    assert kind == 'voice' and data['state'] == 'result' and data['ok'] is False and 'micro' in data['msg']


def test_retained_spoken_text_is_ignored(hub):
    got = []
    hub.voice.on_message = lambda sub, data: got.append(sub)
    t = object.__new__(transport.MqttTransport)
    t.hub = hub
    msg = lambda sub, retain: types.SimpleNamespace(topic='irhub/voice/' + sub, payload=b'{"text":"x"}', retain=retain)  # noqa: E731
    t._dispatch(msg('result', True))
    t._dispatch(msg('result', False))
    t._dispatch(msg('status', True))
    assert got == ['result', 'status']
