"""Bộ hiểu câu: mô hình trùng scikit-learn, chuẩn hóa, và các câu ĐÃ TỪNG phát nhầm trên máy thật."""
import csv
import json
import os
import sys
import unicodedata

import pytest

from irhub import ac_codec
from irhub.db import now_ms
from irhub.nlu import model, numbers, rules, textnorm
from test_ac_codec import ON_AUTO_25, panasonic

HERE = os.path.dirname(os.path.abspath(__file__))
NLU = os.path.join(os.path.dirname(os.path.dirname(HERE)), 'nlu')


@pytest.fixture
def home(make_app):
    """Giống nhà thật: một điều hòa Panasonic tên "1" ở Phòng ngủ; phòng khách, phòng họp không có thiết bị."""
    app, hub = make_app(SEED_DEMO=False)
    ids = [hub.db.run('INSERT INTO rooms (name, created_at) VALUES (?, 0)', (n,))[0] for n in ('Phòng khách', 'Phòng ngủ', 'Phòng họp')]
    did, _ = hub.db.run("INSERT INTO devices (room_id, type, name, created_at) VALUES (?, 'ac', '1', 0)", (ids[1],))
    hub.db.run("INSERT INTO commands (device_id, key, label, kind, raw, created_at, updated_at) VALUES (?, 'power', 'Nguồn', 'raw', ?, 0, 0)",
               (did, json.dumps(panasonic(ON_AUTO_25))))
    hub.db.run("UPDATE slaves SET room_id = ? WHERE id = 'esp-7c20'", (ids[1],))
    hub.cfg.ACTION_GAP_MS = 0
    hub.did = did
    return hub


def did_what(hub, text):
    dev, a, _ = hub.voice.understand(text)
    return (a['action'], a.get('value')) if a else None


def test_json_model_equals_scikit_learn():
    m = model.load(model.PATH)
    with open(os.path.join(HERE, 'data', 'nlu_parity.json'), encoding='utf-8') as f:
        rows = json.load(f)
    assert len(rows) >= 50 and len(m.classes) == 24
    for r in rows:
        assert m.predict(r['text'])[0] == r['intent']
        assert all(abs(a - b) < 1e-9 for a, b in zip(m.scores(r['text']), r['scores']))


def test_rule_literals_are_nfc():
    with open(rules.__file__, encoding='utf-8') as f:
        src = f.read()
    assert src == unicodedata.normalize('NFC', src), 'chữ trong luật phải là NFC như câu đã chuẩn hóa'


@pytest.mark.parametrize('text,out', [
    ('hai lăm độ', '25 độ'), ('hai mươi sáu độ', '26 độ'), ('hai sáu độ', '26 độ'), ('mười tám độ', '18 độ'),
    ('hăm ba độ', '23 độ'), ('một trăm hai mươi phút', '120 phút'), ('kênh một trăm linh năm', 'kênh 105'),
    ('năm phần trăm', '5 phần trăm'), ('một chút', 'một chút'), ('ba mẹ', 'ba mẹ'), ('hai điều hòa', 'hai điều hòa'),
])
def test_numbers(text, out):
    assert numbers.to_digits(text) == out


def test_tidy():
    assert textnorm.tidy('Điều HOÀ 26°C') == 'điều hòa 26 độ'
    assert textnorm.tidy('huỷ hẹn giờ ti vi 30p') == 'hủy hẹn giờ tivi 30 phút'
    assert textnorm.tidy('lúc 22:30') == 'lúc 22:30'


def test_restore_accents():
    m = model.load(model.PATH)
    assert m.restore('bat dieu hoa phong khach') == 'bật điều hòa phòng khách'
    assert m.restore('bat tat ca dieu hoa') == 'bật tất cả điều hòa'
    assert m.restore('tắt tivi') == 'tắt tivi'


NEVER_SEND = [      # mỗi câu đều đã từng làm phát nhầm (hoặc cùng dạng)
    'bật kênh 1', 'tăng âm lượng tivi 1 nấc', 'tắt tivi 1', 'tắt đảo gió điều hòa', 'độ ẩm điều hòa 20%',
    'bật điều hòa phòng bếp', 'tắt điều hòa phòng ngủ con', 'tắt điều hòa phòng sếp', 'tắt điều hòa phòng mẹ',
    'điều hòa phòng sếp 20 độ', 'bật điều hòa nhà hàng xóm', 'chuyển điều hòa sang chế độ ngủ', 'tắt đèn điều hòa',
    'điều hòa bật rồi', 'điều hòa chạy', 'mua điều hòa 18 triệu', 'điều hòa dùng được 20 năm', 'điều hòa giảm giá',
    'con mèo làm tắt điều hòa rồi', 'bật ion điều hòa', 'tắt điều hòa lúc nửa đêm', 'đừng tắt điều hòa',
    'dung tat dieu hoa', 'dung ngat dieu hoa', 'dừng tắt điều hòa', 'không được bật điều hòa', 'tắt các cái',
    'sau 2 tiếng điều hòa vẫn chưa mát lắm', 'tắt điều hòa phòng khách', 'nếu nóng thì bật điều hòa',
    'bật điều hòa và tắt tivi', 'bật điều hòa 30 phút', 'hẹn 2 tiếng nữa gọi thợ sửa điều hòa',
]


@pytest.mark.parametrize('nlu', [True, False])
def test_never_sends_by_mistake(home, nlu):
    home.cfg.VOICE_NLU = nlu
    for text in NEVER_SEND:
        assert did_what(home, text) is None, text


def test_safety_without_model_file(home):
    home.voice.model = None
    for text in NEVER_SEND:
        assert did_what(home, text) is None, text
    assert did_what(home, 'bật điều hòa') == ('power', 'on')
    assert did_what(home, 'bat dieu hoa') == ('power', 'on')


@pytest.mark.parametrize('text', ['điều hòa tắt chưa', 'điều hòa bật chưa', 'điều hòa có bật không', 'dieu hoa tat chua',
                                  'điều hòa đang 26 độ', 'điều hòa 26 độ chưa nhỉ', 'sao điều hòa lại tắt'])
def test_questions_only_answer(home, text):
    assert did_what(home, text) == ('status', None)


def test_cancel_phrases_never_power_off(home):
    for text in ('không tự động tắt điều hòa nữa', 'tắt timer điều hòa', 'đừng hẹn giờ điều hòa nữa'):
        assert did_what(home, text) == ('cancel_timer', [])


@pytest.mark.parametrize('text,want', [
    ('bật điều hòa', ('power', 'on')), ('bật tất cả điều hòa', ('power', 'on')), ('bat tat ca dieu hoa', ('power', 'on')),
    ('tắt hết điều hòa', ('power', 'off')), ('tắt điều hòa 1', ('power', 'off')), ('bật 1', None),
    ('điều hòa hai lăm độ', ('temp', 25)), ('điều hòa phòng ngủ 24', ('temp', 24)), ('cho phòng ngủ mát hơn', ('temp', 24)),
    ('tăng nhiệt độ lên 3 độ', ('temp', 28)), ('tăng nhiệt độ lên 27 độ', ('temp', 27)), ('giảm nhiệt độ 1 độ', ('temp', 24)),
    ('lạnh quá tắt điều hòa đi', ('power', 'off')), ('điều hòa gió mạnh', ('fan', '3')), ('máy lạnh hút ẩm', ('mode', 'dry')),
    ('tắt điều hòa sau nửa tiếng', ('timer', 'off')), ('một tiếng rưỡi nữa bật máy lạnh', ('timer', 'on')),
])
def test_real_home_commands(home, text, want):
    got = did_what(home, text)
    assert got == want or (want is None and got in (None, ('power', 'on')))


def test_state_coded_ac_resends_absolute_but_not_relative(home):
    sent = []
    home.deliver = lambda slave, ir: (sent.append(ir), ('ok', 1))[1]
    r = home.voice.handle_text('giảm nhiệt độ điều hòa', 'typed')
    assert r['ok'] is False and not sent and 'đang tắt' in r['msg']        # phát lúc này sẽ là mã TẮT
    assert home.voice.handle_text('bật điều hòa', 'typed')['ok'] and len(sent) == home.cfg.AC_REPEAT
    assert home.voice.handle_text('bật điều hòa', 'typed')['ok'] and len(sent) == 2 * home.cfg.AC_REPEAT
    assert home.voice.handle_text('giảm nhiệt độ điều hòa', 'typed')['ok'] and len(sent) == 3 * home.cfg.AC_REPEAT


def test_status_answer_sends_nothing(home):
    home.deliver = lambda *a: pytest.fail('câu hỏi không được phát IR')
    r = home.voice.handle_text('điều hòa đang bao nhiêu độ', 'typed')
    assert r['ok'] and '25°C' in r['msg'] and 'ước tính' in r['msg']


def test_room_names_containing_known_places(make_app):
    _, hub = make_app(SEED_DEMO=False)
    for name in ('Phòng khách lớn', 'Phòng ngủ tầng 2'):
        rid, _ = hub.db.run('INSERT INTO rooms (name, created_at) VALUES (?, ?)', (name, now_ms()))
        hub.db.run("INSERT INTO devices (room_id, type, name, created_at) VALUES (?, 'ac', 'Điều hòa', 0)", (rid,))
    assert hub.voice.understand('bật điều hòa phòng khách lớn')[0]['room_name'] == 'Phòng khách lớn'
    assert hub.voice.understand('tắt điều hòa phòng ngủ tầng 2')[0]['room_name'] == 'Phòng ngủ tầng 2'


def test_learned_digit_and_media_buttons(hub, client):
    ir = {'kind': 'protocol', 'protocol': 'NEC', 'value': '0x1', 'bits': 32}
    for i, label in enumerate(('1', '2', 'Pause'), 2):
        hub.captures.upsert_command(2, 'custom_%d' % i, label, ir)
    hub.cfg.ACTION_GAP_MS = 0
    r = client.post('/api/voice/text', json={'text': 'chuyển tivi sang kênh 12'}).get_json()
    assert r['ok'] and client.get('/api/history').get_json()[0]['key'] == 'num_1,num_2'
    assert did_what(hub, 'tạm dừng phim trên tivi') == ('key', 'custom_4')


@pytest.mark.parametrize('text,want', [        # các câu thử trong hướng dẫn
    ('bật tivi phòng khách', (2, 'power', 'on')), ('tăng âm lượng tivi thêm 3 nấc', (2, 'volume', 18)),
    ('bật điều hòa phòng khách 25 độ', (1, 'temp', 25)), ('cho phòng khách mát hơn', (1, 'temp', 24)),
    ('bat dieu hoa phong khach', (1, 'power', 'on')), ('tắt tivi sau 30 phút', (2, 'timer', 'off')),
    ('tắt điều hòa', None), ('bật đèn phòng khách', None), ('hôm nay trời đẹp quá', None),
])
def test_guide_examples(hub, text, want):
    dev, a, _ = hub.voice.understand(text)
    assert ((dev['id'], a['action'], a.get('value')) if a else None) == want


def test_case_files_have_no_wrong_send(tmp_path):
    sys.path.insert(0, NLU)
    try:
        import evaluate
    finally:
        sys.path.remove(NLU)
    hub = evaluate.make_hub(str(tmp_path))
    n = ok = 0
    for name in ('cases.csv', 'cases_blind.csv', 'cases_blind2.csv', 'cases_blind3.csv'):
        with open(os.path.join(NLU, name), encoding='utf-8', newline='') as f:
            for r in csv.DictReader(f):
                res = evaluate.case_ok(r['expect'], evaluate.got(hub, r['text']))
                assert res is not False, r['text']
                n, ok = n + 1, ok + bool(res)
    assert ok >= 0.98 * n


@pytest.mark.parametrize('text,action,value', [
    ('bật điều hòa', 'power', 'on'), ('đặt điều hòa 22 độ', 'temp', 22), ('điều hòa gió mạnh', 'fan', '3'),
    ('điều hòa chế độ hút ẩm', 'mode', 'dry'), ('tắt điều hòa', 'power', 'off'),
])
def test_voice_sends_same_saved_code_as_web_button(home, text, action, value):
    """Nói và bấm nút trên web: cùng một mã, dựng từ mã đã học lưu trong bảng commands."""
    sent = []
    home.deliver = lambda slave, ir: (sent.append(ir), ('ok', 1))[1]
    start = dict(home.get_state({'id': home.did, 'type': 'ac'}), power=1 if value == 'off' else 0)
    home.save_state(home.did, start)
    dev = home.device_row(home.did)
    home.do_action(dev, action, value, source='web', power_on=action != 'power')
    web, sent[:] = list(sent), []
    home.save_state(home.did, start)
    assert home.voice.handle_text(text, 'voice', from_module=True)['ok']
    assert sent == web and web
    learned = ac_codec.detect(panasonic(ON_AUTO_25))
    data = ac_codec.detect(sent[0]['data'])
    assert data.f1 == learned.f1
    changed = {i for i in range(19) if data.data[i] != learned.data[i]}
    assert changed <= {5, 6, 8, 18}                 # chỉ nguồn/chế độ, nhiệt độ, gió, checksum; còn lại y hệt mã đã học


def test_module_result_shows_processing_before_sending(home):
    order = []
    home.deliver = lambda slave, ir: (order.append('ir'), ('ok', 1))[1]
    home.events.publish = lambda kind, data: order.append(data['state']) if kind == 'voice' else None
    home.voice.handle_text('bật điều hòa', 'voice', from_module=True)
    assert order[0] == 'processing' and order[-1] == 'result' and set(order[1:-1]) == {'ir'}
