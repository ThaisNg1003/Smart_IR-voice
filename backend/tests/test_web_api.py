"""API của giao diện IR Voice: thao tác trên bảng điều khiển, trạng thái ước tính, sắp xếp, đồng bộ nhiều máy, lịch sử."""
import queue

import pytest


def action(client, did, act, value=None):
    return client.post('/api/devices/%d/action' % did, json={'action': act, 'value': value})


def state(client, did):
    return client.get('/api/devices/%d' % did).get_json()['state']


# ---------- Danh sách thiết bị: trạng thái + nút đã học ----------
def test_devices_list_has_state_and_commands(client):
    devs = {d['id']: d for d in client.get('/api/devices').get_json()}
    assert devs[1]['state'] == {'power': False, 'temp': 25, 'mode': 'cool', 'fan': 'auto', 'volume': None, 'channel': None,
                                'input': None, 'mute': None, 'freeze': None, 'blank': None}
    assert devs[2]['state']['input'] == 'TV' and devs[5]['state']['input'] == 'HDMI 1'
    assert [c['key'] for c in devs[5]['commands']] == ['power', 'source', 'freeze'] and devs[5]['command_count'] == 3


def test_controls_catalog(client):
    c = client.get('/api/controls').get_json()
    assert [m['label'] for m in c['modes']] == ['Làm mát', 'Sưởi', 'Hút ẩm', 'Quạt']
    assert c['inputs']['tv'] == ['TV', 'HDMI 1', 'HDMI 2', 'USB'] and c['wizard_keys']['ac'][0] == 'power'
    types = client.get('/api/device-types').get_json()
    assert [t['code'] for t in types] == ['tv', 'ac', 'projector', 'other']


# ---------- Thao tác: nhiều lần phát + trạng thái ----------
def test_power_toggle_and_temperature_steps(client):
    r = action(client, 1, 'power', 'toggle').get_json()
    assert (r['label'], r['presses'], r['state']['power']) == ('Bật', 1, True)
    r = action(client, 1, 'temp', 22).get_json()                   # 25 → 22 = 3 lần Nhiệt độ −
    assert (r['label'], r['presses'], r['state']['temp']) == ('Đặt 22°C', 3, 22)
    h = client.get('/api/history').get_json()[0]
    assert (h['label'], h['key'], h['presses'], h['source']) == ('Đặt 22°C', 'temp_down,temp_down,temp_down', 3, 'web')
    r = action(client, 1, 'temp', 99).get_json()                   # chặn ở 30
    assert r['state']['temp'] == 30 and r['label'] == 'Đặt 30°C'


def test_mode_and_fan_cycle(client):
    r = action(client, 1, 'mode', 'fan').get_json()                # cool → heat → dry → fan
    assert (r['presses'], r['state']['mode']) == (3, 'fan')
    r = action(client, 1, 'mode', 'cool').get_json()               # fan → cool: vòng lại
    assert (r['presses'], r['state']['mode'], r['label']) == (1, 'cool', 'Chế độ Làm mát')
    r = action(client, 1, 'fan', '2').get_json()
    assert (r['presses'], r['state']['fan'], r['label']) == (2, '2', 'Gió vừa')


def test_already_in_state_sends_nothing(client):
    n = len(client.get('/api/history').get_json())
    r = action(client, 1, 'temp', 25).get_json()
    assert r['presses'] == 0 and r['history_id'] is None
    assert len(client.get('/api/history').get_json()) == n


def test_tv_volume_channel_mute_input_nav(client):
    assert action(client, 2, 'volume', 18).get_json()['presses'] == 3
    assert action(client, 2, 'channel', 3).get_json()['state']['channel'] == 3
    r = action(client, 2, 'mute', 'toggle').get_json()
    assert (r['label'], r['state']['mute']) == ('Tắt tiếng', True)
    assert action(client, 2, 'mute', 'toggle').get_json()['label'] == 'Bật tiếng'
    r = action(client, 2, 'input', 'HDMI 2').get_json()            # TV → HDMI 1 → HDMI 2
    assert (r['presses'], r['state']['input']) == (2, 'HDMI 2')
    assert action(client, 2, 'key', 'ok').get_json()['label'] == 'OK'
    assert action(client, 2, 'key', 'custom_1').get_json()['label'] == 'Nút “Netflix”'


def test_missing_key_is_409(client):
    r = action(client, 5, 'blank', 'toggle')
    assert r.status_code == 409 and r.get_json()['key'] == 'blank' and r.get_json()['label'] == 'Tắt hình'
    r = action(client, 4, 'temp', 20)                              # điều hòa phòng ngủ chỉ học nút Nguồn
    assert r.status_code == 409 and r.get_json()['key'] == 'temp_down'


@pytest.mark.parametrize('act,value', [('temp', '25'), ('mode', 'turbo'), ('volume', 5), ('power', 'maybe'), ('bogus', 1)])
def test_action_validation(client, act, value):
    assert action(client, 1, act, value).status_code == 400        # volume không dùng cho điều hòa


def test_failed_press_keeps_state(client, hub):
    hub.sim_fail_ack = True                                         # bộ phát giả không trả ACK
    r = action(client, 1, 'temp', 23)
    assert r.status_code == 504 and state(client, 1)['temp'] == 25
    h = client.get('/api/history').get_json()[0]
    assert (h['status'], h['presses'], h['key']) == ('timeout', 1, 'temp_down')


def test_offline_slave(client):
    r = action(client, 5, 'power', 'toggle')                        # bộ phát phòng họp mất kết nối
    assert r.status_code == 503 and r.get_json()['state']['power'] is False


def test_room_without_transmitter(client):
    client.patch('/api/slaves/esp-7c20', json={'room_id': None})       # phòng ngủ không còn bộ phát
    n = len(client.get('/api/history').get_json())
    r = action(client, 4, 'power', 'toggle')
    assert r.status_code == 409 and r.get_json()['error'] == 'no_slave' and 'Cài đặt › Bộ phát IR' in r.get_json()['message']
    assert len(client.get('/api/history').get_json()) == n           # không phát gì thì không ghi lịch sử
    assert client.post('/api/send', json={'command_id': 23}).status_code == 409


def test_single_button_send_updates_state(client):
    client.post('/api/send', json={'command_id': 2})              # Nhiệt độ + của điều hòa phòng khách
    st = state(client, 1)
    assert st['temp'] == 26 and st['power'] is True               # điều chỉnh được nghĩa là đang bật
    client.post('/api/send', json={'command_id': 1})              # Nguồn: bật/tắt luân phiên
    assert state(client, 1)['power'] is False


def test_manual_state_correction(client):
    r = client.put('/api/devices/2/state', json={'power': True, 'volume': 40, 'input': 'USB'}).get_json()
    assert r['state']['volume'] == 40 and r['state']['input'] == 'USB'


@pytest.mark.parametrize('body', [{'temp': 15}, {'temp': '25'}, {'power': 1}, {'input': 'VGA'}, {'volume': 101}])
def test_state_validation(client, body):
    assert client.put('/api/devices/2/state' if 'temp' not in body else '/api/devices/1/state', json=body).status_code == 400


def test_state_reset_on_type_change_and_removed_with_device(client, hub):
    client.put('/api/devices/1/state', json={'temp': 18})
    d = client.patch('/api/devices/1', json={'type': 'tv'}).get_json()
    assert d['state']['temp'] is None and d['state']['input'] == 'TV'
    client.delete('/api/devices/1')
    assert not hub.db.one('SELECT * FROM device_state WHERE device_id = 1')


def test_new_device_gets_default_state(client):
    d = client.post('/api/devices', json={'room_id': 3, 'type': 'ac', 'name': 'Điều hòa phòng họp'}).get_json()
    assert d['state']['temp'] == 25 and d['commands'] == []


# ---------- Sắp xếp ----------
def test_reorder_rooms_devices_commands(client):
    assert client.put('/api/order', json={'kind': 'room', 'ids': [3, 1, 2]}).status_code == 200
    assert [r['id'] for r in client.get('/api/rooms').get_json()] == [3, 1, 2]
    client.post('/api/rooms', json={'name': 'Bếp'})                 # phòng mới chưa xếp → cuối
    assert client.get('/api/rooms').get_json()[-1]['name'] == 'Bếp'
    client.put('/api/order', json={'kind': 'device', 'ids': [2, 1]})
    assert [d['id'] for d in client.get('/api/devices').get_json() if d['room_id'] == 1] == [2, 1]
    client.put('/api/order', json={'kind': 'command', 'ids': [19, 6]})
    assert [c['id'] for c in client.get('/api/devices/2/commands').get_json()][:2] == [19, 6]


@pytest.mark.parametrize('body', [
    {'kind': 'room', 'ids': []}, {'kind': 'x', 'ids': [1]}, {'kind': 'room', 'ids': [1, 1]},
    {'kind': 'room', 'ids': [999]}, {'kind': 'room', 'ids': ['1']}, {'kind': 'room'},
])
def test_reorder_validation(client, body):
    assert client.put('/api/order', json=body).status_code == 400


def test_order_cleaned_on_delete(client, hub):
    client.put('/api/order', json={'kind': 'device', 'ids': [2, 1]})
    client.put('/api/order', json={'kind': 'command', 'ids': [19, 6]})
    client.delete('/api/devices/2')
    left = hub.db.all('SELECT kind, item_id FROM ui_order ORDER BY kind, item_id')
    assert left == [{'kind': 'device', 'item_id': 1}]


# ---------- Đồng bộ nhiều trình duyệt ----------
def drain(q):
    out = []
    while True:
        try:
            out.append(q.get_nowait())
        except queue.Empty:
            return out


def test_changed_event_on_config_change(client, hub):
    q = hub.events.subscribe()
    client.post('/api/rooms', json={'name': 'Bếp'}, headers={'X-Client-Id': 'abc'})
    msgs = [m for m in drain(q) if m.startswith('event: changed')]
    assert len(msgs) == 1 and '"/api/rooms"' in msgs[0] and '"abc"' in msgs[0]
    # gửi lệnh, thao tác, gõ lệnh, lỗi kiểm tra dữ liệu: không báo "changed"
    client.post('/api/send', json={'command_id': 6})
    client.post('/api/devices/2/action', json={'action': 'volume', 'value': 16})
    client.post('/api/voice/text', json={'text': 'tắt tivi'})
    client.post('/api/rooms', json={'name': ''})
    assert not [m for m in drain(q) if m.startswith('event: changed')]


# ---------- Lịch sử: phân trang, lọc ----------
def test_history_paging_and_filters(client, hub):
    for i in range(7):
        hub.db.run("INSERT INTO history (at, device_name, source, status) VALUES (?, 'x', ?, ?)",
                   (1000 + i // 2, 'voice' if i % 3 == 0 else 'web', 'ok' if i % 2 else 'timeout'))
    page1 = client.get('/api/history?limit=3').get_json()
    last = page1[-1]
    page2 = client.get('/api/history?limit=3&before=%d&before_id=%d' % (last['at'], last['id'])).get_json()
    page3 = client.get('/api/history?limit=3&before=%d&before_id=%d' % (page2[-1]['at'], page2[-1]['id'])).get_json()
    ids = [h['id'] for h in page1 + page2 + page3]
    assert len(ids) == 7 == len(set(ids))                          # không trùng, không sót kể cả khi cùng `at`
    assert all(h['source'] == 'voice' for h in client.get('/api/history?filter=voice').get_json())
    assert all(h['source'] == 'web' for h in client.get('/api/history?filter=web').get_json())
    assert all(h['status'] != 'ok' for h in client.get('/api/history?filter=fail').get_json())
