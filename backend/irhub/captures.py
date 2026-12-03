"""Hộp chờ tín hiệu (bảng captures): tín hiệu đã thu nhưng chưa gán cho nút nào.

Nguồn vào:
  - lệnh terminal `ir hoc` (source = 'cli') và nút "Thu tín hiệu mới" trên trang Hộp chờ (source = 'web'):
    thu 3 lần qua LearnManager như học mã, xong thì lưu vào đây thay vì lưu thành nút;
  - nhập file JSON của thư mục temp/ / temp2/ (source = 'import').
Phân loại: kind 'protocol' = phân tích được giao thức (temp/ cũ), kind 'raw' = chưa phân tích được (temp2/ cũ).
Gán một tín hiệu cho (thiết bị, nút) sẽ tạo/ghi đè dòng commands rồi đánh dấu status = 'da_gan'.
So sánh: mỗi tín hiệu được so với các nút đã lưu và tín hiệu khác trong Hộp chờ (duplicates). Trùng với nút cũ thì
"dùng lại" (link): tín hiệu được đánh dấu đã gán vào nút đó, không tạo nút mới. Thư viện ir_library gợi ý hãng/nút.

Cũng chứa upsert_command(): ghi một nút vào bảng commands (dùng chung cho học mã và gán từ Hộp chờ).
"""
import json
import re

from . import ac_codec, ir_decode, ir_frames, ir_library
from .db import now_ms
from .ma_chuan import code_key

STATUSES = ('moi', 'da_gan', 'bo_qua')
SOURCES = ('web', 'cli', 'import')
MAX_RAW = 2048


def clean_name(name, fallback):
    name = re.sub(r'\s+', ' ', name).strip() if isinstance(name, str) else ''
    return (name or fallback)[:60]


def raw_from(value):
    """Kiểm tra mảng xung: list số nguyên dương, 3–2048 phần tử. Trả list hoặc None."""
    if not isinstance(value, list) or not 3 <= len(value) <= MAX_RAW:
        return None
    out = []
    for v in value:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v < 1000000:
            return None
        out.append(int(v))
    return out


def analyze(raw):
    """Mảng xung → dict lệnh (kind protocol nếu giải mã được, ngược lại raw). raw luôn được giữ."""
    frame = ir_frames.normalize(raw) or raw
    decoded = ir_decode.decode(frame)
    if decoded:
        return dict(decoded, kind='protocol', raw=frame, carrier_khz=40 if decoded['protocol'] == 'SONY' else 38)
    return {'kind': 'raw', 'raw': frame, 'carrier_khz': 38}


class Captures:
    def __init__(self, hub):
        self.hub = hub
        self.db = hub.db

    # ---------- đọc ----------
    @staticmethod
    def public(row, with_raw=False):
        out = {k: row[k] for k in ('id', 'at', 'name', 'kind', 'protocol', 'value', 'address', 'command', 'bits',
                                   'carrier_khz', 'match_pct', 'code_key', 'status', 'command_id', 'source')}
        raw = json.loads(row['raw'])
        out['raw_len'] = len(raw)
        out['goi_y'] = ir_library.suggest(row)
        if with_raw:
            out['raw'] = raw
        return out

    def list(self, status='moi'):
        if status == 'all':
            rows = self.db.all('SELECT * FROM captures ORDER BY at DESC, id DESC LIMIT 500')
        else:
            rows = self.db.all('SELECT * FROM captures WHERE status = ? ORDER BY at DESC, id DESC LIMIT 500', (status,))
        out = [self.public(r) for r in rows]
        for c, r in zip(out, rows):            # tín hiệu đang chờ: kèm danh sách trùng để giao diện mời "dùng lại"
            if r['status'] == 'moi':
                c['duplicates'] = self.duplicates(r['code_key'], json.loads(r['raw']), skip_capture=r['id'])
        return out

    def get(self, cid):
        return self.db.one('SELECT * FROM captures WHERE id = ?', (cid,))

    def counts(self):
        return {r['status']: r['n'] for r in self.db.all('SELECT status, COUNT(*) AS n FROM captures GROUP BY status')}

    @staticmethod
    def as_command(row):
        c = {k: row[k] for k in ('kind', 'protocol', 'value', 'address', 'command', 'bits', 'carrier_khz')}
        c['raw'] = json.loads(row['raw']) if isinstance(row['raw'], str) else row['raw']
        return c

    def duplicates(self, key, raw, skip_capture=None, skip_command=None):
        """Nút đã lưu và tín hiệu trong Hộp chờ trùng mã này (cùng code_key; với RAW so thêm mảng xung).
        skip_command = (device_id, key) của chính nút đang học lại, không tính là trùng."""
        is_raw = key.startswith('RAW/')

        def same(row):
            if row['code_key'] == key:
                return True
            if is_raw and row['kind'] == 'raw' and row['raw']:
                try:
                    return ir_frames.same_frame(raw, json.loads(row['raw']))
                except ValueError:
                    return False
            return False
        flag = 1 if is_raw else 0
        cmds = self.db.all('SELECT c.id, c.device_id, c.label, c.key, c.kind, c.code_key, c.raw, d.name AS device, r.name AS room '
                           'FROM commands c JOIN devices d ON d.id = c.device_id JOIN rooms r ON r.id = d.room_id '
                           "WHERE c.code_key = ? OR (c.kind = 'raw' AND ? = 1)", (key, flag))
        caps = self.db.all("SELECT id, name, kind, code_key, raw FROM captures WHERE status = 'moi' AND id IS NOT ? "
                           "AND (code_key = ? OR (kind = 'raw' AND ? = 1))", (skip_capture, key, flag))
        skip = tuple(skip_command) if skip_command else None
        return {'commands': [{'id': r['id'], 'device_id': r['device_id'], 'room': r['room'], 'device': r['device'],
                              'label': r['label'], 'key': r['key']}
                             for r in cmds if (r['device_id'], r['key']) != skip and same(r)],
                'captures': [{'id': r['id'], 'name': r['name']} for r in caps if same(r)]}

    # ---------- ghi ----------
    def add(self, cmd, name=None, source='web', match_pct=None):
        """Lưu một tín hiệu vào Hộp chờ. cmd = kết quả học (kind, protocol…, raw). Trả (dòng công khai, trùng)."""
        raw = cmd['raw'] if isinstance(cmd['raw'], list) else json.loads(cmd['raw'])
        key = code_key(dict(cmd, raw=raw))
        now = now_ms()
        name = clean_name(name, 'tam_%s' % __import__('time').strftime('%Y%m%d_%H%M%S'))
        cid, _ = self.db.run('INSERT INTO captures (at, name, kind, protocol, value, address, command, bits, carrier_khz, raw, match_pct, '
                             'code_key, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                             (now, name, cmd['kind'], cmd.get('protocol'), cmd.get('value'), cmd.get('address'), cmd.get('command'),
                              cmd.get('bits'), cmd.get('carrier_khz') or 38, json.dumps(raw), match_pct, key,
                              source if source in SOURCES else 'web'))
        row = self.public(self.get(cid))
        dup = self.duplicates(key, raw, skip_capture=cid)
        self.hub.events.publish('capture', dict(row, duplicates=dup))
        return row, dup

    def update(self, cid, name=None, status=None):
        if name is not None:
            self.db.run('UPDATE captures SET name = ? WHERE id = ?', (clean_name(name, 'tam'), cid))
        if status is not None:
            self.db.run('UPDATE captures SET status = ? WHERE id = ?', (status, cid))
        return self.public(self.get(cid))

    def delete(self, cid):
        return self.db.run('DELETE FROM captures WHERE id = ?', (cid,))[1]

    def import_record(self, rec):
        """Nhập một file JSON của temp/ hoặc temp2/ (định dạng của lệnh `ir hoc` cũ). Chạy lại không nhân đôi.
        Trả (dòng công khai, mới tạo?) hoặc ném ValueError nếu file không dùng được."""
        if not isinstance(rec, dict):
            raise ValueError('Không phải object JSON')
        raw = raw_from(rec.get('raw'))
        if raw is None:
            raise ValueError('Thiếu mảng raw hợp lệ (3–2048 số nguyên dương)')
        cmd = analyze(raw)                   # phân tích lại từ xung, không tin trường giao thức trong file
        khz = rec.get('khz') or rec.get('carrier_khz')
        if isinstance(khz, int) and 30 <= khz <= 60:
            cmd['carrier_khz'] = khz
        name = clean_name(rec.get('ten') or rec.get('name'), 'nhap')
        key = code_key(cmd)
        old = self.db.one('SELECT * FROM captures WHERE name = ? AND code_key = ?', (name, key))
        if old:
            return self.public(old), False
        pct = rec.get('match_pct')
        row, _ = self.add(cmd, name, 'import', pct if isinstance(pct, int) else None)
        return row, True

    def upsert_command(self, device_id, key, label, c, match_pct=None, replace=False):
        """Ghi nút (device_id, key). Trả (command_id, None) hoặc (None, 'exists' | 'label_exists')."""
        now = now_ms()
        exists = self.db.one('SELECT id FROM commands WHERE device_id = ? AND key = ?', (device_id, key))
        if exists and not replace:
            return None, 'exists'
        others = self.db.all('SELECT label FROM commands WHERE device_id = ? AND key <> ?', (device_id, key))
        if any(o['label'].casefold() == label.casefold() for o in others):
            return None, 'label_exists'
        raw = c.get('raw')
        row = (label, c['kind'], c.get('protocol'), c.get('value'), c.get('address'), c.get('command'), c.get('bits'),
               c.get('carrier_khz') or 38, json.dumps(raw) if c['kind'] == 'raw' else None, match_pct, code_key(c), now)
        if exists:
            self.db.run('UPDATE commands SET label=?, kind=?, protocol=?, value=?, address=?, command=?, bits=?, carrier_khz=?, raw=?, '
                        'match_pct=?, code_key=?, updated_at=? WHERE id=?', row + (exists['id'],))
            return exists['id'], None
        cid, _ = self.db.run('INSERT INTO commands (label, kind, protocol, value, address, command, bits, carrier_khz, raw, match_pct, '
                             'code_key, updated_at, device_id, key, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                             row + (device_id, key, now))
        return cid, None

    def fill_from_library(self, device_id, key):
        """Nút vừa lưu khớp thư viện → thiết bị dùng được thêm các chức năng khác mà không cần học tiếp.
        - Tivi (ir_library): điền các nút còn thiếu bằng mã cùng hãng. Không ghi đè nút đã có (khóa, tên hoặc mã trùng).
          Không điền khi thiết bị khác loại, hoặc đã có mã giao thức của điều khiển khác (trộn hai điều khiển sẽ phát nhầm).
        - Điều hòa có giao thức đã biết (ac_codec, vd Panasonic): không tạo nút, vì mỗi lần bấm phát một mã mang đủ
          nguồn, nhiệt độ, chế độ, gió dựng từ mã vừa học; chỉ báo lại để giao diện hiện cho người dùng biết.
        Thiết bị chưa ghi hãng thì ghi hãng. Trả {brand, type_label, added: [tên nút], codec} hoặc None khi không khớp."""
        row = self.db.one('SELECT kind, raw, code_key, protocol, value, bits, address, command FROM commands '
                          'WHERE device_id = ? AND key = ?', (device_id, key))
        dev = self.db.one('SELECT type, brand FROM devices WHERE id = ?', (device_id,))
        if not row or not dev:
            return None
        if dev['type'] == 'ac':
            tpl = ac_codec.detect(json.loads(row['raw'] or '[]')) if row['kind'] == 'raw' else None
            if not tpl:
                return None
            if not dev['brand']:
                self.db.run('UPDATE devices SET brand = ? WHERE id = ?', (tpl.name, device_id))
            return {'brand': tpl.name, 'type_label': 'Điều hòa', 'added': [], 'codec': tpl.name}
        plan = ir_library.fill_plan(row)
        if not plan or dev['type'] != plan['type']:
            return None
        have = self.db.all('SELECT key, label, kind, code_key, protocol, value, bits, address, command FROM commands '
                           'WHERE device_id = ?', (device_id,))
        if any(h['kind'] == 'protocol' and ir_library.family(h) != plan['family'] for h in have):
            return None
        keys = {h['key'] for h in have}
        labels = {h['label'].casefold() for h in have}
        codes = {h['code_key'] for h in have}
        added = []
        for b in plan['buttons']:
            if b['key'] in keys or b['label'].casefold() in labels or code_key(b['cmd']) in codes:
                continue
            if self.upsert_command(device_id, b['key'], b['label'], b['cmd'])[0]:
                added.append(b['label'])
        if not dev['brand']:
            self.db.run('UPDATE devices SET brand = ? WHERE id = ?', (plan['brand'], device_id))
        return {'brand': plan['brand'], 'type_label': plan['type_label'], 'added': added, 'codec': None}

    def link(self, cid, command_id):
        """Dùng lại nút cũ: tín hiệu trùng mã một nút đã lưu → đánh dấu đã gán vào nút đó, không tạo nút mới.
        Trả (command_id, None) hoặc (None, 'not_found' | 'not_same')."""
        row = self.get(cid)
        cmd = self.db.one('SELECT id FROM commands WHERE id = ?', (command_id,))
        if not row or not cmd:
            return None, 'not_found'
        dup = self.duplicates(row['code_key'], json.loads(row['raw']), skip_capture=cid)
        if command_id not in [d['id'] for d in dup['commands']]:
            return None, 'not_same'
        self.db.run("UPDATE captures SET status = 'da_gan', command_id = ? WHERE id = ?", (command_id, cid))
        return command_id, None

    def assign(self, cid, device_id, key, label, replace=False):
        """Biến tín hiệu trong Hộp chờ thành nút của thiết bị. Trả (command_id, None) hoặc (None, lý do).
        Nút đích đã có đúng mã này → dùng lại nút đó (không cần replace)."""
        row = self.get(cid)
        if not row:
            return None, 'not_found'
        same = self.db.one('SELECT id FROM commands WHERE device_id = ? AND key = ?', (device_id, key))
        if same and same['id'] in [d['id'] for d in self.duplicates(row['code_key'], json.loads(row['raw']), cid)['commands']]:
            return self.link(cid, same['id'])
        cmd_id, why = self.upsert_command(device_id, key, label, self.as_command(row), row['match_pct'], replace)
        if cmd_id:
            self.db.run("UPDATE captures SET status = 'da_gan', command_id = ? WHERE id = ?", (cmd_id, cid))
        return cmd_id, why
