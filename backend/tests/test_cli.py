"""Lệnh terminal `ir` (tools/ir_cli.py) gọi backend thật qua HTTP."""
import json
import os
import sys
import threading

import pytest
from werkzeug.serving import make_server

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools'))
import ir_cli  # noqa: E402


@pytest.fixture
def cli(make_app, monkeypatch, capsys):
    app, hub = make_app(PI_LOCAL_TX=True, PIN='2468')
    hub.register_pi_local()
    srv = make_server('127.0.0.1', 0, app, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(ir_cli, 'api', ir_cli.Api('http://127.0.0.1:%d' % srv.server_port))
    monkeypatch.setattr(ir_cli, 'PIN', '2468')

    def run(*argv):
        code = ir_cli.main(list(argv))
        return code, capsys.readouterr().out
    yield run, hub
    srv.shutdown()


def test_norm_ignores_accents_and_case():
    assert ir_cli.norm('Phòng Khách') == ir_cli.norm('phong khach') == 'phongkhach'
    assert ir_cli.norm('Nhiệt độ −') == 'nhietdo-'


def test_kiemtra_logs_in_with_pin(cli):
    run, _ = cli
    code, out = run('kiemtra')
    assert code == 0 and 'pi-local' in out and 'Phát Pi : OK' in out


def test_phat_by_names_via_pi_local(cli):
    run, hub = cli
    code, out = run('phat', 'phong khach/tivi/am luong +', '--qua', 'pi-local', '--lap', '2', '--cach', '10')
    assert code == 0 and out.count('Đã phát') == 2
    h = hub.db.all('SELECT slave_id, source, label FROM history ORDER BY id DESC LIMIT 2')
    assert all(r['slave_id'] == 'pi-local' and r['source'] == 'cli' and r['label'] == 'Âm lượng +' for r in h)


def test_phat_unknown_name_lists_choices(cli):
    run, _ = cli
    code, out = run('phat', 'phong khach/tu lanh/bat')
    assert code == 1 and 'không tìm thấy' in out and 'Tivi' in out


def test_hoc_to_inbox_then_assign(cli):
    run, hub = cli
    code, out = run('hoc', 'dieuhoa_on')
    assert code == 0 and 'Hộp chờ: #1' in out, out
    code, out = run('gan', '1', 'phong khach/dieu hoa/bat 25 do')
    assert code == 0, out
    cmd = hub.db.one("SELECT key, label FROM commands WHERE label = 'bat 25 do'")
    assert cmd['key'].startswith('custom_')
    code, out = run('ds')
    assert 'bat 25 do' in out and 'Hộp chờ: 0' in out


def test_hoc_gan_direct(cli):
    run, hub = cli
    code, out = run('hoc', '--gan', 'phong ngu/quat/hen gio')
    assert code == 0 and 'Đã lưu nút "hen gio"' in out, out
    assert hub.db.one("SELECT COUNT(*) AS n FROM commands WHERE label = 'hen gio'")['n'] == 1


def test_xuat_nhap_roundtrip(cli, tmp_path):
    run, hub = cli
    run('hoc', 'quat_on')
    code, out = run('xuat', str(tmp_path))
    assert code == 0
    files = list((tmp_path / 'temp2').glob('*.json'))
    assert len(files) == 1 and json.loads(files[0].read_text(encoding='utf-8'))['ten'] == 'quat_on'
    code, out = run('nhap', str(tmp_path))
    assert code == 0 and '0 mới, 1 đã có' in out


def test_hoc_same_code_then_dunglai(cli):
    run, hub = cli
    run('hoc', 'dh_on')
    run('gan', '1', 'phong khach/dieu hoa/bat 25 do')
    code, out = run('hoc', 'dh_on_lai')                     # giả lập phát lại đúng mã đó
    assert code == 0 and 'Trùng mã với nút' in out and 'bat 25 do' in out, out
    code, out = run('ds')
    assert 'ir dunglai 2' in out
    n = hub.db.one('SELECT COUNT(*) AS n FROM commands')['n']
    code, out = run('dunglai', '2')
    assert code == 0 and 'Đã dùng lại nút "bat 25 do"' in out, out
    assert hub.db.one('SELECT COUNT(*) AS n FROM commands')['n'] == n
    assert hub.db.one('SELECT status FROM captures WHERE id = 2')['status'] == 'da_gan'


def test_hoc_yes_reuses_automatically(cli):
    run, hub = cli
    run('hoc', 'a')
    run('gan', '1', 'phong khach/dieu hoa/bat')
    code, out = run('hoc', 'b', '-y')
    assert code == 0 and 'Đã dùng lại nút' in out, out
