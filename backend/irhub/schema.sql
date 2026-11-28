-- Cơ sở dữ liệu SQLite của bộ trung tâm (Raspberry Pi 4B) – phiên bản cấu trúc 8
-- Phòng → Thiết bị (+ trạng thái ước tính) → Nút (mã IR); bộ phát ESP8266 theo phòng; Hộp chờ; lịch sử lệnh.
-- Thời gian *_at, last_seen tính bằng mili giây Unix (UTC).
--
-- File này chỉ dùng khi tạo CSDL MỚI. CSDL đã có được nâng cấp bằng migrations.py
-- (đánh số qua PRAGMA user_version). Sửa cấu trúc: sửa file này VÀ thêm một bước nâng cấp.

CREATE TABLE IF NOT EXISTS rooms (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  name        TEXT    NOT NULL UNIQUE COLLATE NOCASE CHECK (length(trim(name)) BETWEEN 1 AND 24),
  created_at  INTEGER NOT NULL
);

-- Loại thiết bị, đúng 4 loại của giao diện: bảng điều khiển riêng cho điều hòa, tivi, máy chiếu;
-- 'other' (quạt, loa, đèn…) chỉ có các nút tự học.
CREATE TABLE IF NOT EXISTS device_types (
  code        TEXT    PRIMARY KEY CHECK (code GLOB '[a-z]*' AND length(code) BETWEEN 2 AND 20),
  label       TEXT    NOT NULL,
  sort_order  INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO device_types (code, label, sort_order) VALUES
  ('tv', 'Tivi', 1), ('ac', 'Điều hòa', 2), ('projector', 'Máy chiếu', 3), ('other', 'Thiết bị IR', 4);

-- Bộ phát ESP8266. id = mã chip do firmware tự gửi lên (vd "esp-a1f3c2").
-- Một phòng có thể có nhiều bộ phát (phòng lớn, thiết bị ở nhiều hướng). room_id NULL = chưa gán phòng.
-- kind 'pi_local': bộ phát ảo id = 'pi-local' = module IR 360° gắn trên chính Raspberry Pi (không qua MQTT).
CREATE TABLE IF NOT EXISTS slaves (
  id          TEXT    PRIMARY KEY,
  name        TEXT    NOT NULL,
  kind        TEXT    NOT NULL DEFAULT 'esp8266' CHECK (kind IN ('esp8266', 'pi_local')),
  room_id     INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
  online      INTEGER NOT NULL DEFAULT 0,
  ip          TEXT,
  rssi        INTEGER,
  fw          TEXT,
  last_seen   INTEGER
);
CREATE INDEX IF NOT EXISTS idx_slaves_room ON slaves (room_id);

-- slave_id: bộ phát riêng của thiết bị. NULL = tự chọn bộ phát của phòng (ưu tiên bộ đang hoạt động).
-- Tên thiết bị không trùng trong cùng một phòng (để lệnh giọng nói xác định đúng thiết bị).
CREATE TABLE IF NOT EXISTS devices (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  room_id     INTEGER NOT NULL REFERENCES rooms(id) ON DELETE RESTRICT,
  type        TEXT    NOT NULL REFERENCES device_types(code) ON UPDATE CASCADE ON DELETE RESTRICT,
  name        TEXT    NOT NULL COLLATE NOCASE CHECK (length(trim(name)) BETWEEN 1 AND 30),
  brand       TEXT    NOT NULL DEFAULT '',
  slave_id    TEXT    REFERENCES slaves(id) ON DELETE SET NULL,
  created_at  INTEGER NOT NULL,
  UNIQUE (room_id, name)
);
CREATE INDEX IF NOT EXISTS idx_devices_slave ON devices (slave_id);
CREATE INDEX IF NOT EXISTS idx_devices_type ON devices (type);

-- Một nút trên remote của thiết bị.
-- kind = 'protocol': nhận dạng được giao thức → protocol, value (mã đầy đủ để phát), address, command, bits.
-- kind = 'raw': không nhận dạng được → raw = mảng JSON thời gian xung (µs), bắt đầu bằng mark.
-- Mã nút (key) và tên nút (label) đều không trùng trong cùng một thiết bị.
-- code_key: mã chuẩn để dò trùng / tra thư viện mã, vd "NEC/4/2", "SONY12/1/18", "RAW/8A3F01C2/583" (ma_chuan.py).
CREATE TABLE IF NOT EXISTS commands (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  device_id   INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
  key         TEXT    NOT NULL CHECK (key GLOB '[a-z0-9_]*' AND length(key) BETWEEN 1 AND 20),
  label       TEXT    NOT NULL COLLATE NOCASE CHECK (length(trim(label)) BETWEEN 1 AND 20),
  kind        TEXT    NOT NULL CHECK (kind IN ('protocol', 'raw')),
  protocol    TEXT,
  value       TEXT,                          -- hex, vd "0x20DF10EF"
  address     TEXT,
  command     TEXT,
  bits        INTEGER,
  carrier_khz INTEGER NOT NULL DEFAULT 38,
  raw         TEXT /*JSON_CHECK*/ CHECK (raw IS NULL OR json_valid(raw)) /*END_JSON_CHECK*/,
  match_pct   INTEGER,
  code_key    TEXT,
  created_at  INTEGER NOT NULL,
  updated_at  INTEGER NOT NULL,
  UNIQUE (device_id, key),
  UNIQUE (device_id, label),
  CHECK ((kind = 'protocol' AND protocol IS NOT NULL AND value IS NOT NULL) OR (kind = 'raw' AND raw IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_commands_code ON commands (code_key);

-- Lịch sử lệnh: một dòng cho mỗi thao tác (một thao tác có thể phát nhiều nút, vd "Đặt 22°C" = 3 lần Nhiệt độ −).
-- label: tên thao tác hiển thị ("Bật", "Đặt 24°C", "Âm lượng 19"); key: các mã nút đã phát, cách nhau dấu phẩy.
-- source: web = bấm nút, voice = giọng nói, typed = gõ lệnh, cli = lệnh `ir` trên terminal.
-- Lưu bản sao tên phòng/thiết bị để vẫn đọc được khi đã xóa hay đổi tên.
-- status 'not_understood': câu nói/câu gõ không hiểu được (text giữ nguyên câu, để xem lại).
-- Bản ghi cũ hơn settings['history.retention_days'] ngày được tự động xóa.
CREATE TABLE IF NOT EXISTS history (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  at          INTEGER NOT NULL,
  device_id   INTEGER REFERENCES devices(id) ON DELETE SET NULL,
  room_name   TEXT,
  device_name TEXT,
  key         TEXT,
  label       TEXT,
  source      TEXT    NOT NULL CHECK (source IN ('web', 'voice', 'typed', 'cli')),
  text        TEXT,                          -- câu nói / câu gõ
  slave_id    TEXT,
  status      TEXT    NOT NULL CHECK (status IN ('ok', 'timeout', 'offline', 'error', 'not_understood')),
  latency_ms  INTEGER,
  presses     INTEGER NOT NULL DEFAULT 1,     -- số lần phát IR của thao tác
  CHECK (status = 'not_understood' OR device_name IS NOT NULL),
  CHECK (status <> 'not_understood' OR (source IN ('voice', 'typed') AND text IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_history_at ON history (at DESC);
CREATE INDEX IF NOT EXISTS idx_history_device ON history (device_id, at DESC);

-- Trạng thái ước tính của thiết bị (IR không báo ngược): cập nhật sau mỗi lần phát thành công,
-- người dùng chỉnh lại được khi lệch (PUT /api/devices/<id>/state). Cột không dùng cho loại thiết bị nào thì để NULL.
--   power: mọi loại · temp/mode/fan: điều hòa · volume/input: tivi, máy chiếu · channel/mute: tivi · freeze/blank: máy chiếu
CREATE TABLE IF NOT EXISTS device_state (
  device_id   INTEGER PRIMARY KEY REFERENCES devices(id) ON DELETE CASCADE,
  power       INTEGER NOT NULL DEFAULT 0 CHECK (power IN (0, 1)),
  temp        INTEGER CHECK (temp IS NULL OR temp BETWEEN 16 AND 30),
  mode        TEXT    CHECK (mode IS NULL OR mode IN ('cool', 'heat', 'dry', 'fan')),
  fan         TEXT    CHECK (fan IS NULL OR fan IN ('auto', '1', '2', '3')),
  volume      INTEGER CHECK (volume IS NULL OR volume BETWEEN 0 AND 100),
  channel     INTEGER CHECK (channel IS NULL OR channel BETWEEN 1 AND 9999),
  input       TEXT    CHECK (input IS NULL OR length(input) BETWEEN 1 AND 20),
  mute        INTEGER CHECK (mute IS NULL OR mute IN (0, 1)),
  freeze      INTEGER CHECK (freeze IS NULL OR freeze IN (0, 1)),
  blank       INTEGER CHECK (blank IS NULL OR blank IN (0, 1)),
  updated_at  INTEGER NOT NULL
);

-- Thứ tự hiển thị do người dùng sắp xếp (phòng, thiết bị, nút tự tạo). Không có dòng = xếp theo id.
CREATE TABLE IF NOT EXISTS ui_order (
  kind        TEXT    NOT NULL CHECK (kind IN ('room', 'device', 'command')),
  item_id     INTEGER NOT NULL,
  pos         INTEGER NOT NULL,
  PRIMARY KEY (kind, item_id)
);

-- Hộp chờ: tín hiệu đã thu nhưng chưa gán cho nút nào (thu từ lệnh `ir hoc`, trang Hộp chờ, hoặc nhập file temp/).
-- kind 'protocol' = phân tích được giao thức (thư mục temp/ cũ); 'raw' = chưa phân tích được (thư mục temp2/ cũ).
-- raw luôn được giữ (kể cả khi giải mã được) để phát thử và để nhận dạng lại về sau.
-- status: moi (chờ gán) | da_gan (đã thành nút command_id) | bo_qua (người dùng bỏ qua).
CREATE TABLE IF NOT EXISTS captures (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  at          INTEGER NOT NULL,
  name        TEXT    NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 60),
  kind        TEXT    NOT NULL CHECK (kind IN ('protocol', 'raw')),
  protocol    TEXT,
  value       TEXT,
  address     TEXT,
  command     TEXT,
  bits        INTEGER,
  carrier_khz INTEGER NOT NULL DEFAULT 38,
  raw         TEXT    NOT NULL /*JSON_CHECK*/ CHECK (json_valid(raw)) /*END_JSON_CHECK*/,
  match_pct   INTEGER,
  code_key    TEXT    NOT NULL,
  status      TEXT    NOT NULL DEFAULT 'moi' CHECK (status IN ('moi', 'da_gan', 'bo_qua')),
  command_id  INTEGER REFERENCES commands(id) ON DELETE SET NULL,
  source      TEXT    NOT NULL DEFAULT 'web' CHECK (source IN ('web', 'cli', 'import')),
  CHECK (kind = 'raw' OR (protocol IS NOT NULL AND value IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_captures_status ON captures (status, at DESC);
CREATE INDEX IF NOT EXISTS idx_captures_code ON captures (code_key);

-- Hẹn giờ một lần đang chờ ("tắt điều hòa sau 30 phút"). Chạy xong, hủy hoặc quá hạn 10 phút thì xóa dòng.
CREATE TABLE IF NOT EXISTS timers (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  device_id   INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
  action      TEXT    NOT NULL CHECK (action IN ('on', 'off')),
  due_at      INTEGER NOT NULL,
  created_at  INTEGER NOT NULL,
  source      TEXT    NOT NULL CHECK (source IN ('voice', 'typed')),
  text        TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_timers_due ON timers (due_at);
CREATE INDEX IF NOT EXISTS idx_timers_device ON timers (device_id);

-- Cài đặt dạng khóa–giá trị
CREATE TABLE IF NOT EXISTS settings (
  key         TEXT PRIMARY KEY,
  value       TEXT NOT NULL
);
INSERT OR IGNORE INTO settings (key, value) VALUES ('history.retention_days', '90');
