"""Thư viện mã: nhận ra hãng từ tín hiệu đầu tiên, tự điền các nút còn lại, giọng nói dùng được nút đã điền."""
import pytest

from irhub import ir_decode, ir_library
from irhub.ma_chuan import code_key

NEC_VOL_UP = ir_decode.encode('NEC', ir_decode.nec_value(0x04, 0x02))       # LG Âm lượng +


@pytest.mark.parametrize('protocol, address, command, bits, value', [
    ('NEC', 4, 2, None, '0x20DF40BF'),             # LG Âm lượng + (mã ghi trong thư viện)
    ('SAMSUNG', 7, 2, None, '0xE0E040BF'),         # Samsung Nguồn
    ('SONY', 1, 21, 12, None),
])
def test_make_matches_decoder(protocol, address, command, bits, value):
    m = ir_decode.make(protocol, address, command, bits)
    assert ir_decode.decode(ir_decode.encode(protocol, int(m['value'], 16), m['bits'])) == m
    assert (int(m['address'], 16), int(m['command'], 16)) == (address, command)
    if value:
        assert m['value'] == value


def test_every_library_button_round_trips():
    for fam, buttons in ir_library.BUTTONS.items():
        assert fam in ir_library.BRANDS
        for key, no in buttons.items():
            c = ir_library.command(fam, no)
            assert code_key(c) == '%s/%d/%d' % (fam[0], fam[1], no)
            assert ir_library.suggest(code_key(c))['key'] == key


def test_fill_plan_only_for_a_known_button():
    plan = ir_library.fill_plan('NEC/4/2')
    assert plan['brand'] == 'LG' and plan['type'] == 'tv' and len(plan['buttons']) == 7
    assert ir_library.fill_plan('NEC/4/99') is None             # đúng hãng nhưng số lệnh lạ: không đoán
    assert ir_library.fill_plan('RAW/ABCD1234/131') is None and ir_library.fill_plan('NEC/200/1') is None


def _new_tv(client, room_id=2, name='Tivi LG'):
    r = client.post('/api/devices', json={'name': name, 'type': 'tv', 'room_id': room_id})
    assert r.status_code in (200, 201)
    return r.get_json()['id']


def _capture_nec(client, hub, frame=NEC_VOL_UP):
    r = client.post('/api/captures/listen', json={'name': 'lg'}).get_json()
    hub.receiver._token += 1                                    # dừng 3 lần bấm giả, tự đưa khung vào
    for _ in range(3):
        hub.learn._on_frame(list(frame))
    return client.get('/api/captures/listen/' + r['session']).get_json()['capture']['id']


def test_first_signal_fills_the_rest_and_voice_uses_them(client, hub):
    dev = _new_tv(client)
    r = client.post('/api/captures/%d/assign' % _capture_nec(client, hub),
                    json={'device_id': dev, 'key': 'vol_up', 'label': 'Âm lượng +'}).get_json()
    lib = r['library']
    assert lib['brand'] == 'LG' and lib['type_label'] == 'Tivi'
    assert lib['added'] == ['Nguồn', 'Âm lượng −', 'Tắt tiếng', 'Kênh +', 'Kênh −', 'Nguồn vào']
    keys = {c['key']: c['code_key'] for c in hub.db.all('SELECT key, code_key FROM commands WHERE device_id = ?', (dev,))}
    assert keys == {'vol_up': 'NEC/4/2', 'power': 'NEC/4/8', 'vol_down': 'NEC/4/3', 'mute': 'NEC/4/9',
                    'ch_up': 'NEC/4/0', 'ch_down': 'NEC/4/1', 'source': 'NEC/4/11'}
    assert hub.db.one('SELECT brand FROM devices WHERE id = ?', (dev,))['brand'] == 'LG'

    sent = []
    real = hub.transport.send
    hub.transport.send = lambda sid, ir, timeout: (sent.append(ir), real(sid, ir, timeout))[1]
    v = client.post('/api/voice/text', json={'text': 'bật tivi phòng ngủ', 'source': 'voice'}).get_json()
    assert v['ok'], v['msg']
    assert sent[-1] == {'type': 'protocol', 'protocol': 'NEC', 'value': '0x20DF10EF', 'bits': 32}     # Nguồn LG, nút được điền
    v = client.post('/api/voice/text', json={'text': 'tắt tiếng tivi phòng ngủ', 'source': 'voice'}).get_json()
    assert v['ok'], v['msg']
    assert sent[-1]['value'] == ir_decode.make('NEC', 4, 9)['value']


def test_learn_save_fills_too(client, hub):
    dev = _new_tv(client)
    r = client.post('/api/learn', json={'device_id': dev, 'key': 'power'}).get_json()
    hub.receiver._token += 1
    for _ in range(3):
        hub.learn._on_frame(list(ir_decode.encode('NEC', ir_decode.nec_value(4, 8))))
    saved = client.post('/api/learn/%s/save' % r['session'], json={'label': 'Nguồn'}).get_json()
    assert len(saved['library']['added']) == 6


def test_learned_buttons_are_never_overwritten(client, hub):
    dev = _new_tv(client)
    hub.captures.upsert_command(dev, 'mute', 'Câm', {'kind': 'raw', 'raw': [9000, 4500, 560]})
    r = client.post('/api/captures/%d/assign' % _capture_nec(client, hub),
                    json={'device_id': dev, 'key': 'vol_up', 'label': 'Âm lượng +'}).get_json()
    assert 'Tắt tiếng' not in r['library']['added'] and len(r['library']['added']) == 5
    assert hub.db.one("SELECT label, kind FROM commands WHERE device_id = ? AND key = 'mute'", (dev,)) == {'label': 'Câm', 'kind': 'raw'}


def test_no_fill_for_other_remote_or_type(client, hub):
    # Tivi mẫu (id 2) đã có mã SAMSUNG: không trộn mã LG vào
    r = client.post('/api/captures/%d/assign' % _capture_nec(client, hub),
                    json={'device_id': 2, 'key': 'custom_9', 'label': 'LG vol'}).get_json()
    assert r['library'] is None
    # Điều hòa (id 1) khác loại với thư viện tivi
    r = client.post('/api/captures/%d/assign' % _capture_nec(client, hub),
                    json={'device_id': 1, 'key': 'custom_9', 'label': 'LG vol'}).get_json()
    assert r['library'] is None
    # Mã đúng hãng LG nhưng số lệnh không có trong thư viện: không đoán
    dev = _new_tv(client)
    odd = ir_decode.encode('NEC', ir_decode.nec_value(4, 0x55))
    r = client.post('/api/captures/%d/assign' % _capture_nec(client, hub, odd),
                    json={'device_id': dev, 'key': 'custom_1', 'label': 'Lạ'}).get_json()
    assert r['library'] is None
    assert len(client.get('/api/devices/%d' % dev).get_json()['commands']) == 1
