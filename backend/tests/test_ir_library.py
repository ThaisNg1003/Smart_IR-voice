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
    """Mỗi nút trong thư viện: sinh mã → phát thành xung → mắt thu giải mã → nhận lại đúng hãng và đúng nút."""
    n = 0
    for fam, (brand, typ, buttons) in ir_library.FAMILIES.items():
        assert len(set(buttons.values())) == len(buttons)                 # một mã chỉ một nút
        for key, no in buttons.items():
            c = ir_library.command(fam, no)
            heard = ir_decode.decode(ir_decode.encode(c['protocol'], int(c['value'], 16), c['bits']))
            assert ir_library.identify(dict(heard, kind='protocol')) == (fam, no)
            s = ir_library.suggest(dict(heard, kind='protocol'))
            assert (s['brand'], s['type'], s['key']) == (brand, typ, key)
            n += 1
    assert n == 23 + 23 + 24 + 16 + 17 + 11 + 7 + 11


@pytest.mark.parametrize('brand, key, value', [
    # mã đã công bố rộng rãi của từng hãng, đối chiếu với mã thư viện sinh ra
    ('LG', 'power', '0x20DF10EF'), ('LG', 'mute', '0x20DF906F'), ('LG', 'source', '0x20DFD02F'), ('LG', 'ok', '0x20DF22DD'),
    ('Samsung', 'power', '0xE0E040BF'), ('Samsung', 'vol_up', '0xE0E0E01F'), ('Samsung', 'ok', '0xE0E016E9'),
    ('Toshiba', 'power', '0x02FD48B7'), ('Epson', 'power', '0xC1AA09F6'), ('Sony', 'power', '0xA90'), ('Sony', 'num_1', '0x010'),
])
def test_library_codes_match_published_values(brand, key, value):
    fam = next(f for f, v in ir_library.FAMILIES.items() if v[0] == brand)
    assert ir_library.command(fam, ir_library.FAMILIES[fam][2][key])['value'] == value


def test_fill_plan_only_for_a_known_button():
    lg = dict(ir_decode.make('NEC', 4, 2), kind='protocol')
    plan = ir_library.fill_plan(lg)
    assert plan['brand'] == 'LG' and plan['type'] == 'tv' and len(plan['buttons']) == 23
    assert ir_library.fill_plan('NEC/4/2')['brand'] == 'LG'                       # mã chuẩn cũng dùng được
    assert ir_library.fill_plan(dict(ir_decode.make('NEC', 4, 99), kind='protocol')) is None   # số lệnh lạ: không đoán
    assert ir_library.fill_plan('RAW/ABCD1234/131') is None and ir_library.fill_plan('NEC/200/1') is None
    epson = dict(ir_decode.make('NEC', 0x83, 0x90, sub=0x55), kind='protocol')
    assert ir_library.fill_plan(epson)['brand'] == 'Epson'
    assert ir_library.fill_plan(dict(ir_decode.make('NEC', 0x83, 0x90), kind='protocol')) is None   # NEC thường 0x83: không phải Epson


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
    assert lib['added'][:6] == ['Nguồn', 'Âm lượng −', 'Tắt tiếng', 'Kênh +', 'Kênh −', 'Nguồn vào'] and len(lib['added']) == 22
    keys = {c['key']: c['code_key'] for c in hub.db.all('SELECT key, code_key FROM commands WHERE device_id = ?', (dev,))}
    assert len(keys) == 23 and {k: keys[k] for k in ('vol_up', 'power', 'mute', 'source', 'ok', 'num_5')} == {
        'vol_up': 'NEC/4/2', 'power': 'NEC/4/8', 'mute': 'NEC/4/9', 'source': 'NEC/4/11', 'ok': 'NEC/4/68', 'num_5': 'NEC/4/21'}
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
    assert len(saved['library']['added']) == 22


def test_learned_buttons_are_never_overwritten(client, hub):
    dev = _new_tv(client)
    hub.captures.upsert_command(dev, 'mute', 'Câm', {'kind': 'raw', 'raw': [9000, 4500, 560]})
    r = client.post('/api/captures/%d/assign' % _capture_nec(client, hub),
                    json={'device_id': dev, 'key': 'vol_up', 'label': 'Âm lượng +'}).get_json()
    assert 'Tắt tiếng' not in r['library']['added'] and len(r['library']['added']) == 21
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


def test_panasonic_ac_is_recognised_not_filled(client, hub):
    """Điều hòa Panasonic: một mã đã học là đủ mọi chức năng (ac_codec dựng mã theo trạng thái), không tạo thêm nút."""
    from test_ac_codec import ON_AUTO_25, panasonic
    dev = client.post('/api/devices', json={'name': 'Máy lạnh', 'type': 'ac', 'room_id': 3}).get_json()['id']
    r = client.post('/api/learn', json={'device_id': dev, 'key': 'power'}).get_json()
    hub.receiver._token += 1
    for _ in range(3):
        hub.learn._on_frame(panasonic(ON_AUTO_25))
    saved = client.post('/api/learn/%s/save' % r['session'], json={'label': 'Nguồn'}).get_json()
    assert saved['library'] == {'brand': 'Panasonic', 'type_label': 'Điều hòa', 'added': [], 'codec': 'Panasonic'}
    d = client.get('/api/devices/%d' % dev).get_json()
    assert d['codec'] == 'Panasonic' and d['brand'] == 'Panasonic' and [c['key'] for c in d['commands']] == ['power']
    sent = []
    hub.deliver = lambda slave, ir: (sent.append(ir), ('ok', 5))[1]
    v = client.post('/api/voice/text', json={'text': 'điều hòa phòng họp 22 độ', 'source': 'voice'}).get_json()
    assert v['ok'], v['msg']
    assert sent and ac_codec_temp(sent[-1]) == 22


def ac_codec_temp(ir):
    from irhub import ac_codec
    return ac_codec.detect(ir['data']).data[6] >> 1


def test_epson_projector_fills_and_voice_uses_it(client, hub):
    """Máy chiếu Epson (NEC mở rộng 0x83 0x55): học nút Nguồn → điền 10 nút, mã giữ đúng byte địa chỉ của remote."""
    dev = client.post('/api/devices', json={'name': 'Máy chiếu Epson', 'type': 'projector', 'room_id': 2}).get_json()['id']
    power = ir_decode.encode('NEC', ir_decode.nec_value(0x83, 0x90, sub=0x55))
    r = client.post('/api/learn', json={'device_id': dev, 'key': 'power'}).get_json()
    hub.receiver._token += 1
    for _ in range(3):
        hub.learn._on_frame(list(power))
    saved = client.post('/api/learn/%s/save' % r['session'], json={'label': 'Nguồn'}).get_json()
    assert saved['library']['brand'] == 'Epson' and len(saved['library']['added']) == 10
    vals = {c['key']: c['value'] for c in hub.db.all('SELECT key, value FROM commands WHERE device_id = ?', (dev,))}
    assert vals['power'] == '0xC1AA09F6' and all(v.startswith('0xC1AA') for v in vals.values())
    sent = []
    hub.deliver = lambda slave, ir: (sent.append(ir), ('ok', 5))[1]
    v = client.post('/api/voice/text', json={'text': 'bật máy chiếu phòng ngủ', 'source': 'voice'}).get_json()
    assert v['ok'], v['msg']
    assert sent[-1]['value'] == '0xC1AA09F6'
