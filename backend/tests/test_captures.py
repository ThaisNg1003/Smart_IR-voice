"""Hộp chờ tín hiệu, bộ phát tại Pi (pi-local), mã chuẩn, nâng cấp CSDL v5 → v6."""
import os
import sqlite3
import time

import pytest

from irhub import ir_decode, migrations
from irhub.ma_chuan import code_key

NEC = ir_decode.encode('NEC', ir_decode.nec_value(0x04, 0x02))


def wait_done(client, sid, t=8):
    end = time.time() + t
    while time.time() < end:
        s = client.get('/api/captures/listen/' + sid).get_json()
        if s['state'] != 'waiting':
            return s
        time.sleep(0.1)
    raise AssertionError('quá giờ')


@pytest.fixture
def local(make_app):
    app, hub = make_app(PI_LOCAL_TX=True)
    hub.register_pi_local()
    return app.test_client(), hub


# ---------- mã chuẩn ----------
def test_code_key():
    d = ir_decode.decode(NEC)
    assert code_key(dict(d, kind='protocol')) == 'NEC/4/2'
    sony = ir_decode.decode(ir_decode.encode('SONY', ir_decode.sony_value(1, 18), 12))
    assert code_key(dict(sony, kind='protocol')) == 'SONY12/1/18'
    assert code_key({'kind': 'raw', 'raw': [3500, 1750, 430]}).startswith('RAW/') and code_key({'kind': 'raw', 'raw': '[1,2,3]'}).endswith('/3')


# ---------- thu vào Hộp chờ ----------
def test_listen_saves_capture(client, hub):
    r = client.post('/api/captures/listen', json={'name': 'dieuhoa_on', 'source': 'cli'})
    assert r.status_code == 200
    s = wait_done(client, r.get_json()['session'])
    assert s['state'] == 'done' and s['capture']['name'] == 'dieuhoa_on' and s['capture']['kind'] == 'raw'
    assert s['capture']['source'] == 'cli' and s['capture']['code_key'].startswith('RAW/')
    lst = client.get('/api/captures').get_json()
    assert [c['name'] for c in lst] == ['dieuhoa_on'] and 'raw' not in lst[0]
    assert client.get('/api/system').get_json()['captures_new'] == 1


def test_listen_protocol_and_duplicate(client, hub):
    r = client.post('/api/captures/listen', json={'name': 'tv_vol'}).get_json()
    hub.receiver._token += 1                                    # dừng 3 lần bấm giả, tự đưa khung NEC vào
    for _ in range(3):
        hub.learn._on_frame(list(NEC))
    s = client.get('/api/captures/listen/' + r['session']).get_json()
    assert s['state'] == 'done' and s['capture']['kind'] == 'protocol' and s['capture']['code_key'] == 'NEC/4/2'
    # cùng mã lần hai → báo trùng với tín hiệu đang chờ
    r2 = client.post('/api/captures/listen', json={'name': 'tv_vol_2'}).get_json()
    hub.receiver._token += 1
    for _ in range(3):
        hub.learn._on_frame(list(NEC))
    s2 = client.get('/api/captures/listen/' + r2['session']).get_json()
    assert [d['name'] for d in s2['duplicates']['captures']] == ['tv_vol']


def test_assign_capture_to_button(client, hub):
    s = wait_done(client, client.post('/api/captures/listen', json={'name': 'bat'}).get_json()['session'])
    cid = s['capture']['id']
    r = client.post('/api/captures/%d/assign' % cid, json={'device_id': 1, 'key': 'custom_1', 'label': 'Bật 25°C'})
    assert r.status_code == 200, r.get_json()
    cmd = hub.db.one('SELECT * FROM commands WHERE id = ?', (r.get_json()['id'],))
    assert cmd['kind'] == 'raw' and cmd['code_key'] == s['capture']['code_key'] and cmd['label'] == 'Bật 25°C'
    assert client.get('/api/captures').get_json() == []
    assert client.get('/api/captures?status=da_gan').get_json()[0]['command_id'] == cmd['id']
    # nút đã có mã KHÁC → 409 nếu không replace (cùng mã thì dùng lại, xem test_assign_to_same_button_with_same_code_reuses)
    s2 = _listen_nec(client, hub, 'khac')
    r2 = client.post('/api/captures/%d/assign' % s2['capture']['id'], json={'device_id': 1, 'key': 'custom_1', 'label': 'Khác'})
    assert r2.status_code == 409 and r2.get_json()['error'] == 'exists'


def test_capture_patch_delete_and_validation(client):
    s = wait_done(client, client.post('/api/captures/listen', json={}).get_json()['session'])
    cid = s['capture']['id']
    assert s['capture']['name'].startswith('tam_')
    assert client.patch('/api/captures/%d' % cid, json={'name': 'quat_on', 'status': 'bo_qua'}).get_json()['status'] == 'bo_qua'
    assert client.patch('/api/captures/%d' % cid, json={'status': 'da_gan'}).status_code == 400
    assert client.get('/api/captures/%d' % cid).get_json()['raw_len'] > 100
    assert client.delete('/api/captures/%d' % cid).get_json() == {'ok': True}
    assert client.get('/api/captures/%d' % cid).status_code == 404
    assert client.get('/api/captures?status=xyz').status_code == 400


def test_import_temp_files_is_idempotent(client):
    recs = [{'ten': 'tv_power', 'giao_thuc': 'NEC', 'raw': NEC},
            {'ten': 'dieuhoa_on', 'giao_thuc': 'UNKNOWN', 'raw': [3500, 1750] + [430, 1300] * 40 + [430]},
            {'ten': 'hong', 'raw': 'abc'}]
    r = client.post('/api/captures/import', json={'records': recs}).get_json()
    assert [c['kind'] for c in r['created']] == ['protocol', 'raw'] and r['errors'][0]['index'] == 2
    r2 = client.post('/api/captures/import', json={'records': recs[:2]}).get_json()
    assert r2['created'] == [] and len(r2['skipped']) == 2


# ---------- bộ phát tại Pi ----------
def test_pi_local_registered_and_protected(local):
    client, hub = local
    s = next(x for x in client.get('/api/slaves').get_json() if x['id'] == 'pi-local')
    assert s['kind'] == 'pi_local' and s['online'] is True
    assert client.delete('/api/slaves/pi-local').get_json()['error'] == 'local'
    assert client.post('/api/slaves/pi-local/identify').get_json()['error'] == 'not_supported'
    assert 'pi-local' not in hub.check_stale(now=10 ** 15)      # không bao giờ bị coi là mất kết nối vì thiếu status
    hub.on_slave_status('pi-local', {'online': False})          # MQTT không được giả mạo bộ phát tại Pi
    assert hub.db.one("SELECT online FROM slaves WHERE id = 'pi-local'")['online'] == 1


def test_send_via_pi_local_and_history_source(local):
    client, hub = local
    r = client.post('/api/send', json={'command_id': 6, 'slave_id': 'pi-local', 'source': 'cli'})
    assert r.status_code == 200, r.get_json()
    h = client.get('/api/history').get_json()[0]
    assert h['slave_id'] == 'pi-local' and h['source'] == 'cli'
    assert client.post('/api/send', json={'command_id': 6, 'slave_id': 'nope'}).status_code == 404


def test_raw_too_long_for_esp_but_ok_on_pi(local):
    client, hub = local
    long_raw = [3500, 1750] + [430, 430] * 300 + [430]
    long_raw = long_raw + [30000] + long_raw                     # 1207 giá trị
    cid, _ = hub.captures.upsert_command(1, 'custom_7', 'Dài', {'kind': 'raw', 'raw': long_raw})
    assert client.post('/api/send', json={'command_id': cid}).get_json()['error'] == 'too_long'   # tự chọn esp-a1f3
    assert client.post('/api/send', json={'command_id': cid, 'slave_id': 'pi-local'}).status_code == 200


def test_capture_test_via_pi_local(local):
    client, hub = local
    s = wait_done(client, client.post('/api/captures/listen', json={}).get_json()['session'])
    r = client.post('/api/captures/%d/test' % s['capture']['id'], json={'slave_id': 'pi-local'})
    assert r.status_code == 200 and r.get_json()['status'] == 'ok'
    assert client.post('/api/captures/%d/test' % s['capture']['id'], json={'slave_id': 'esp-91be'}).status_code == 503


def test_system_reports_hardware(local):
    client, _ = local
    s = client.get('/api/system').get_json()
    assert s['pi_local'] == 'ok' and s['ir_backend'] == 'sim'


# ---------- nâng cấp v5 → v6 ----------
def test_upgrade_v5_to_latest(tmp_path):
    path = str(tmp_path / 'v5.db')
    with open(os.path.join(os.path.dirname(__file__), 'data', 'schema_v5.sql'), encoding='utf-8') as f:
        ddl = f.read()
    c = sqlite3.connect(path)
    c.executescript(ddl)
    c.executescript("""
      INSERT INTO rooms VALUES (1, 'Phòng khách', 1);
      INSERT INTO slaves (id, name, room_id, online) VALUES ('esp-a1', 'Bộ phát', 1, 1);
      INSERT INTO devices VALUES (1, 1, 'tv', 'Tivi', 'LG', 'esp-a1', 1);
      INSERT INTO commands (id, device_id, key, label, kind, protocol, value, address, command, bits, created_at, updated_at)
        VALUES (7, 1, 'vol_up', 'Âm lượng +', 'protocol', 'NEC', '0x20DF40BF', '0x04', '0x02', 32, 1, 1);
      INSERT INTO history (id, at, device_id, device_name, source, status) VALUES (3, 5, 1, 'Tivi', 'web', 'ok');
      INSERT INTO history (id, at, device_id, device_name, source, text, status) VALUES (4, 6, 1, 'Tivi', 'scene', 'Đi ngủ', 'ok');
      INSERT INTO devices VALUES (2, 1, 'fan', 'Quạt', '', NULL, 1);
      INSERT INTO device_state VALUES (1, NULL, 1);
      INSERT INTO scenes VALUES (1, 'Đi ngủ', 1);
      INSERT INTO scene_steps VALUES (1, 1, 1, 7, 500);
      PRAGMA user_version = 5;
    """)
    c.close()
    assert migrations.migrate(path, log=lambda *a: None) == 8
    c = sqlite3.connect(path)
    c.execute('PRAGMA foreign_keys = ON')
    assert c.execute('SELECT code_key FROM commands WHERE id = 7').fetchone()[0] == 'NEC/4/2'
    assert c.execute('SELECT kind FROM slaves').fetchone()[0] == 'esp8266'
    # v7: ngữ cảnh bỏ, lịch sử của ngữ cảnh thành "bấm nút", quạt thành "Thiết bị IR", device_state đủ cột
    assert not c.execute("SELECT 1 FROM sqlite_master WHERE name IN ('scenes', 'scene_steps')").fetchall()
    assert c.execute('SELECT source, text FROM history WHERE id = 4').fetchone() == ('web', 'Đi ngủ')
    assert c.execute('SELECT type FROM devices WHERE id = 2').fetchone()[0] == 'other'
    assert c.execute('SELECT power, volume FROM device_state WHERE device_id = 1').fetchone() == (0, None)
    assert [r[0] for r in c.execute('SELECT code FROM device_types ORDER BY sort_order')] == ['tv', 'ac', 'projector', 'other']
    c.execute("INSERT INTO history (at, device_name, source, status) VALUES (1, 'Tivi', 'cli', 'ok')")
    assert c.execute("INSERT INTO commands (device_id, key, label, kind, protocol, value, created_at, updated_at) "
                     "VALUES (1, 'mute', 'Tắt tiếng', 'protocol', 'NEC', '0x1', 1, 1)").lastrowid == 8
    assert c.execute('PRAGMA foreign_key_check').fetchall() == []
    c.close()
    fresh = str(tmp_path / 'fresh.db')
    migrations.migrate(fresh, log=lambda *a: None)

    def schema(p):
        cc = sqlite3.connect(p)
        rows = cc.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'").fetchall()
        cc.close()
        return {n: ' '.join(s.replace('IF NOT EXISTS ', '').replace('"', '').split()) for n, s in rows}
    assert schema(path) == schema(fresh)


# ---------- thư viện mã, dùng lại nút cũ khi trùng ----------
def test_library_suggests_brand_and_button():
    from irhub import ir_library
    assert ir_library.suggest('NEC/4/2')['text'] == 'Tivi LG · Âm lượng +'
    assert ir_library.suggest('SAMSUNG/7/2')['key'] == 'power'
    assert ir_library.suggest('NEC/4/99')['key'] is None and ir_library.suggest('NEC/4/99')['brand'] == 'LG'
    assert ir_library.suggest('RAW/ABCD1234/131') is None and ir_library.suggest('NEC/200/1') is None


def _listen_nec(client, hub, name):
    r = client.post('/api/captures/listen', json={'name': name}).get_json()
    hub.receiver._token += 1
    for _ in range(3):
        hub.learn._on_frame(list(NEC))
    return client.get('/api/captures/listen/' + r['session']).get_json()


def test_reuse_existing_button_when_same_code(client, hub):
    s = _listen_nec(client, hub, 'lg_vol')
    assert s['goi_y']['text'] == 'Tivi LG · Âm lượng +' and s['capture']['goi_y']['key'] == 'vol_up'
    cid1 = s['capture']['id']
    cmd = client.post('/api/captures/%d/assign' % cid1, json={'device_id': 1, 'key': 'custom_3', 'label': 'LG vol'}).get_json()['id']
    # lần thu sau cùng mã: báo trùng nút cũ, kèm trong danh sách Hộp chờ
    s2 = _listen_nec(client, hub, 'lg_vol_lai')
    assert [d['id'] for d in s2['duplicates']['commands']] == [cmd]
    lst = client.get('/api/captures').get_json()
    assert lst[0]['duplicates']['commands'][0]['label'] == 'LG vol'
    # dùng lại: không tạo nút mới
    n = hub.db.one('SELECT COUNT(*) AS n FROM commands')['n']
    r = client.post('/api/captures/%d/link' % s2['capture']['id'], json={'command_id': cmd})
    assert r.status_code == 200 and r.get_json() == {'id': cmd, 'status': 'da_gan'}
    assert hub.db.one('SELECT COUNT(*) AS n FROM commands')['n'] == n
    # nút không cùng mã → từ chối
    s3 = wait_done(client, client.post('/api/captures/listen', json={}).get_json()['session'])
    assert client.post('/api/captures/%d/link' % s3['capture']['id'], json={'command_id': cmd}).status_code == 409


def test_assign_to_same_button_with_same_code_reuses(client, hub):
    cid1 = _listen_nec(client, hub, 'a')['capture']['id']
    cmd = client.post('/api/captures/%d/assign' % cid1, json={'device_id': 1, 'key': 'custom_4', 'label': 'X'}).get_json()['id']
    cid2 = _listen_nec(client, hub, 'b')['capture']['id']
    r = client.post('/api/captures/%d/assign' % cid2, json={'device_id': 1, 'key': 'custom_4', 'label': 'X'})
    assert r.status_code == 200 and r.get_json()['id'] == cmd          # không báo 409 'exists'


def test_learn_button_warns_duplicate(client, hub):
    cid1 = _listen_nec(client, hub, 'a')['capture']['id']
    cmd = client.post('/api/captures/%d/assign' % cid1, json={'device_id': 1, 'key': 'custom_5', 'label': 'Y'}).get_json()['id']
    r = client.post('/api/learn', json={'device_id': 2, 'key': 'power'}).get_json()
    hub.receiver._token += 1
    for _ in range(3):
        hub.learn._on_frame(list(NEC))
    s = client.get('/api/learn/' + r['session']).get_json()
    assert s['state'] == 'done' and [d['id'] for d in s['duplicates']['commands']] == [cmd] and s['code_key'] == 'NEC/4/2'
