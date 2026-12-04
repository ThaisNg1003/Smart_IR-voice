"""Dựng mã điều hòa Panasonic theo trạng thái (ac_codec). Byte mẫu lấy từ remote thật (21/11/2026)."""
import json

from irhub import ac_codec, ir_decode

F1 = [0x02, 0x20, 0xE0, 0x04, 0x00, 0x00, 0x00, 0x06]
ON_AUTO_25 = [0x02, 0x20, 0xE0, 0x04, 0x00, 0x09, 0x32, 0x80, 0xAF, 0x0D, 0x00, 0x0E, 0xE0, 0x00, 0x00, 0x89, 0x00, 0x00, 0xF4]
OFF_FANHIGH = [0x02, 0x20, 0xE0, 0x04, 0x00, 0x08, 0x32, 0x80, 0x6F, 0x0D, 0x00, 0x0E, 0xE0, 0x00, 0x00, 0x89, 0x00, 0x00, 0xB3]


def frame(data, one=1300, zero=430, mark=430):
    out = [3460, 1740]
    for b in data:
        for j in range(8):
            out += [mark, one if b >> j & 1 else zero]
    return out + [mark]


def panasonic(f2):
    return frame(F1) + [10290] + frame(f2)


def test_detect_real_codes():
    for data in (ON_AUTO_25, OFF_FANHIGH):
        t = ac_codec.detect(panasonic(data))
        assert isinstance(t, ac_codec.PanasonicAC) and t.data == data
    assert len(panasonic(ON_AUTO_25)) == 439                      # đúng độ dài mã đã học


def test_detect_rejects_other_codes():
    assert ac_codec.detect(ir_decode.encode('NEC', ir_decode.nec_value(4, 8))) is None
    bad = list(ON_AUTO_25)
    bad[18] ^= 1                                                   # sai checksum
    assert ac_codec.detect(panasonic(bad)) is None


def test_build_sets_state_and_checksum():
    t = ac_codec.detect(panasonic(ON_AUTO_25))
    raw = t.build({'power': 0, 'temp': 22, 'mode': 'heat', 'fan': '3'})
    assert len(raw) == 439 and ac_codec._bytes(raw[:131]) == F1             # khung 1 giữ đúng byte của mẫu
    assert raw[:4] == [3456, 1728, 432, 432] and raw[131] == 10000         # thời gian chuẩn, không chép số đo
    assert set(raw[2::2]) <= {432, 3456} and set(raw[3::2]) <= {432, 1296, 1728, 10000}
    d = ac_codec.detect(raw).data
    assert d[5] == 0x48 and d[6] == 22 << 1 and d[8] == 0x7F       # tắt · sưởi · 22°C · gió mạnh nhất, giữ đảo gió
    assert d[18] == sum(d[:18]) & 0xFF
    on = ac_codec.detect(t.build({'power': 1, 'temp': 25, 'mode': 'cool', 'fan': 'auto'})).data
    assert on[5] == 0x39 and on[6] == 0x32 and on[8] == 0xAF


def test_canonical_cleans_measured_timing():
    noisy = frame(F1, one=1340, zero=410, mark=460) + [10290] + frame(ON_AUTO_25, one=1250, zero=470, mark=400)
    t = ac_codec.detect(noisy)
    clean = t.canonical()
    assert ac_codec.detect(clean).data == ON_AUTO_25 and clean == ac_codec.PanasonicAC.encode(F1, ON_AUTO_25)


def test_template_prefers_power_key():
    cmds = {'temp_up': {'kind': 'raw', 'raw': json.dumps(panasonic(OFF_FANHIGH))},
            'power': {'kind': 'raw', 'raw': json.dumps(panasonic(ON_AUTO_25))},
            'mode': {'kind': 'protocol', 'raw': '[]'}}
    assert ac_codec.template_for(cmds).data == ON_AUTO_25
    assert ac_codec.template_for({'power': {'kind': 'raw', 'raw': '[9000, 4500, 560]'}}) is None


def test_ac_action_sends_one_state_code(client, hub):
    hub.db.run("UPDATE commands SET kind = 'raw', raw = ?, protocol = NULL, value = NULL, bits = NULL WHERE device_id = 4 "
               "AND key = 'power'", (json.dumps(panasonic(ON_AUTO_25)),))
    sent = []
    hub.deliver = lambda slave, ir: (sent.append(ir), ('ok', 5))[1]
    act = lambda a, v: client.post('/api/devices/4/action', json={'action': a, 'value': v}).get_json()  # noqa: E731
    n = hub.cfg.AC_REPEAT                                          # mỗi thao tác phát lặp lại mã trạng thái n lần
    r = act('power', 'on')
    assert (r['label'], r['presses']) == ('Bật', n)
    r = act('temp', 21)                                            # trước đây cần học Nhiệt độ − ; giờ 1 mã (lặp n lần)
    assert (r['label'], r['presses'], r['state']['temp']) == ('Đặt 21°C', n, 21)
    r = act('mode', 'heat')
    assert r['state']['mode'] == 'heat' and r['presses'] == n
    r = act('power', 'off')
    assert r['state']['power'] is False
    states = [ac_codec.detect(ir['data']).data for ir in sent]
    assert len(states) == 4 * n and all(states[i] == states[i - i % n] for i in range(len(states)))   # n lần cùng mã
    first = states[::n]
    assert [s[5] & 1 for s in first] == [1, 1, 1, 0]
    assert first[1][6] >> 1 == 21 and first[3][6] >> 1 == 21 and first[3][5] >> 4 == 4
    h = client.get('/api/history').get_json()[0]
    assert (h['key'], h['label'], h['presses']) == (','.join(['ac_state'] * n), 'Tắt', n)
    assert act('temp', 21)['presses'] == 0                         # đã đúng trạng thái: không phát



def test_cool_only_is_per_device(client, hub):
    """Mặc định điều hòa 2 chiều: Sưởi chạy bình thường. Chỉ máy đánh dấu 1 chiều mới không nhận/không phát Sưởi
    (máy 1 chiều nhận gói mang chế độ Sưởi thì bỏ qua cả gói, kể cả Bật/Tắt)."""
    for did in (1, 4):
        hub.db.run("UPDATE commands SET kind = 'raw', raw = ?, protocol = NULL, value = NULL, bits = NULL "
                   "WHERE device_id = ? AND key = 'power'", (json.dumps(panasonic(ON_AUTO_25)), did))
    sent = []
    hub.deliver = lambda slave, ir: (sent.append(ir), ('ok', 5))[1]
    act = lambda did, a, v: client.post('/api/devices/%d/action' % did, json={'action': a, 'value': v})  # noqa: E731
    assert act(1, 'mode', 'heat').get_json()['state']['mode'] == 'heat'          # máy 2 chiều: không chặn
    assert client.get('/api/devices/4').get_json()['cool_only'] is False
    hub.save_state(4, dict(hub.get_state(hub.device_row(4)), mode='heat'))      # trạng thái Sưởi lưu từ trước
    d = client.patch('/api/devices/4', json={'cool_only': True}).get_json()
    assert d['cool_only'] is True
    n = len(sent)
    r = act(4, 'mode', 'heat')
    assert r.status_code == 400 and '1 chiều' in r.get_json()['message'] and len(sent) == n
    assert client.put('/api/devices/4/state', json={'mode': 'heat'}).status_code == 400
    r = act(4, 'power', 'on').get_json()
    assert r['state']['mode'] == 'cool' and ac_codec.detect(sent[-1]['data']).data[5] >> 4 == 3   # phát Làm mát
    assert act(1, 'mode', 'heat').status_code == 200                              # máy kia vẫn có Sưởi
    assert client.patch('/api/devices/4', json={'cool_only': False}).get_json()['cool_only'] is False
    assert act(4, 'mode', 'heat').status_code == 200
    assert client.patch('/api/devices/4', json={'cool_only': 'x'}).status_code == 400
