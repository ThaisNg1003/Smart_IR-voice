# REST API của bộ trung tâm

Gốc: `http://<ip-raspberry-pi>:8000/api`. Mọi body và kết quả là JSON. Lỗi trả về `{"error": "<mã>", "message": "<mô tả tiếng Việt>"}`.
Thời gian (`at`, `last_seen`) tính bằng mili giây Unix.

**Đăng nhập:** khi backend đặt `IRHUB_PIN`, mọi API (trừ `/auth`, `/login`, `/logout`) trả `401 {"error": "auth"}` cho tới khi đăng nhập. Đăng nhập thành công đặt cookie `irhub` (nhớ 1 năm); trình duyệt tự gửi cookie cho cả `/events` và `/backup`.

| Method | Đường dẫn | Body | Kết quả | Lỗi |
|---|---|---|---|---|
| GET | `/auth` | — | `{required, ok}` | — |
| POST | `/login` | `{pin}` | `{required, ok}` | 401 `bad_pin`, 429 `locked` (sai 5 lần → khóa 60 giây) |
| POST | `/logout` | — | `{required, ok}` | — |

| Method | Đường dẫn | Body / Query | Kết quả | Lỗi |
|---|---|---|---|---|
| GET | `/system` | — | `uptime_s, cpu_temp_c, disk_used_mb, disk_total_mb, db_size_kb, db_schema, mqtt, ir_receiver, version, simulate, ir_backend (lirc\|sim), ir_rx_device, pi_local (ok\|error\|off), pi_local_device, voice_module (ok\|missing), captures_new` | — |
| GET | `/events` | — | Server-Sent Events: `slave`, `history`, `voice`, `capture`, … | — |
| GET | `/backup` | — | file `.db` (SQLite), bản sao tại thời điểm gọi | — |
| GET | `/backups` | — | `{keep, items: [{name, size_kb, at}]}` bản sao lưu trên Pi (tự động hằng ngày `irhub-YYYYMMDD.db`, và `irhub-truoc-khoi-phuc-*.db`), mới nhất trước | — |
| GET | `/backups/{name}` | — | tải file sao lưu đó | 404 |
| POST | `/restore` | multipart, trường `file` (file `.db`) **hoặc** JSON `{name}` (bản trên Pi) | `{ok, safety_backup}`. File được kiểm tra (`integrity_check`, đúng bảng, không mới hơn phần mềm), nâng cấp lên cấu trúc hiện tại; CSDL đang dùng được lưu thành `safety_backup` trước khi thay. Giữ nguyên khóa đăng nhập | 400 `bad_backup`, 404 |
| GET | `/settings` | — | `{history_retention_days}` | — |
| PATCH | `/settings` | `{history_retention_days}` (0 = giữ mãi, tối đa 3650) | như GET; xóa ngay lịch sử quá hạn | 400 `retention` |
| GET | `/device-types` | — | `[{code, label}]`: `tv` Tivi, `ac` Điều hòa, `projector` Máy chiếu, `other` Thiết bị IR | — |
| GET | `/controls` | — | `{modes: [{id, label}], fans: [{id, label}], inputs: {tv: [...], projector: [...]}, wizard_keys: {loại: [key]}, key_labels: {key: tên}, temp_min, temp_max}` (danh mục của `irhub/actions.py`) | — |
| GET | `/rooms` | — | `[{id, name}]` | — |
| POST | `/rooms` | `{name}` | `{id, name}` | 400 `name`, 409 `exists` |
| PATCH | `/rooms/{id}` | `{name}` | `{id, name}` | 400, 409 `exists`, 404 |
| DELETE | `/rooms/{id}` | — | `{ok}` | 409 `not_empty`, 404 |
| GET | `/devices` | — | `[{id, room_id, type, name, brand, slave_id, state, commands: [{id, key, label, kind}], command_count}]` theo thứ tự sắp xếp. `state` = trạng thái ước tính, xem dưới | — |
| GET | `/devices/{id}` | — | một thiết bị như trên | 404 |
| POST | `/devices/{id}/action` | `{action, value, slave_id?}`, xem **Thao tác** dưới | `{status:"ok", label, latency_ms, presses, state, history_id}`. `presses = 0`: đã đúng trạng thái, không phát, không ghi lịch sử | 409 `missing_key` `{key, label}` (thiết bị chưa học nút cần dùng), 400 `invalid`, lỗi phát như `/send` (kèm `label`, `state`) |
| PUT | `/devices/{id}/state` | trường cần đổi của `state` | `{device_id, state}`. Chỉnh lại trạng thái ước tính khi lệch với thiết bị thật, không phát IR | 400 `state`, 404 |
| PUT | `/order` | `{kind: room\|device\|command, ids: [...]}` | `{ok}`. Lưu thứ tự hiển thị (mục chưa sắp xếp nằm cuối, theo id) | 400 `invalid` |
| POST | `/devices` | `{name, type, room_id, brand?, slave_id?}` (`room_id` phải là số nguyên) | thiết bị (trạng thái mặc định của loại) | 400 `invalid`, 409 `name_exists` |
| PATCH | `/devices/{id}` | trường cần đổi | thiết bị (đổi phòng mà không gửi `slave_id` → `slave_id` về `null`; đổi loại → trạng thái về mặc định) | 400, 404, 409 `name_exists` |
| DELETE | `/devices/{id}` | — | `{ok}` (xóa kèm nút, giữ lịch sử) | 404 |
| GET | `/devices/{id}/commands` | — | `[{id, key, label, kind, protocol, value, address, command, bits, carrier_khz, raw_len, match_pct}]` | — |
| PATCH | `/commands/{id}` | `{label}` | `{id, label}` | 400, 404, 409 `label_exists` |
| DELETE | `/commands/{id}` | — | `{ok}` | 404 |
| POST | `/send` | `{command_id, slave_id?, source?}`: phát MỘT nút (lệnh `ir phat`). `slave_id` ép phát qua một bộ phát (`pi-local` hoặc mã ESP), bỏ trống = tự chọn. `source`: `web` (mặc định) hoặc `cli`. Trạng thái ước tính đổi theo nút (vd `temp_up` → +1°C, `power` → đảo bật/tắt) | `{status:"ok", latency_ms, history_id}` sau khi có ACK (`pi-local`: sau khi ghi xong ra `/dev/lirc`) | 503 `slave_offline`, 504 `no_ack`, 502 `slave_error`, 429 `busy`, 413 `too_long` (RAW dài hơn `ESP_MAX_RAW` gửi cho ESP), 404 `no_slave`, 404 |
| POST | `/learn` | `{device_id, key, force?}` | `{session, captures, timeout_s}`. `force: true` hủy phiên của người khác đang chờ tín hiệu | 404, 400 `key`, 409 `receiver_busy`, 503 `ir_receiver` |
| GET | `/learn/{session}` | — | `{state: waiting\|done\|mismatch\|timeout, count, captures, match_pct?, decoded?, raw_len?, carrier_khz?}` | 404 |
| POST | `/learn/{session}/test` | — | `{status:"ok", latency_ms}` (phát thử qua bộ phát của thiết bị) | như `/send`, 409 `not_ready` |
| POST | `/learn/{session}/save` | `{label, replace?}` | `{id, key, label, library}` (`library`: xem `/captures/{id}/assign`) | 409 `exists` (nút đã có mã), 409 `label_exists` (trùng tên nút khác), 409 `not_ready` |
| DELETE | `/learn/{session}` | — | `{ok}` | — |
| GET | `/slaves` | — | `[{id, name, kind, room_id, online, ip, rssi, fw, last_seen}]`. `kind`: `esp8266` hoặc `pi_local` (bộ phát tại Pi, mã `pi-local`, tự tạo khi `PI_LOCAL_TX=1`) | — |
| PATCH | `/slaves/{id}` | `{room_id \| null, name?}` | bộ phát. Một phòng có thể có nhiều bộ; thiết bị phòng khác đang gán riêng bộ này về `slave_id = null` | 400, 404 |
| DELETE | `/slaves/{id}` | — | `{ok}` (chỉ bộ đang mất kết nối) | 409 `online`, 409 `local` (`pi-local`), 404 |
| POST | `/slaves/{id}/identify` | — | `{ok}` | 503, 400 `not_supported` (`pi-local`), 404 |
| GET | `/history` | `?limit=60&filter=voice\|typed\|web\|cli\|fail&before=<at>&before_id=<id>` (trang sau: `at`, `id` của dòng cuối trang trước) | `[{id, at, device_id, room_name, device_name, key, label, source, text, slave_id, status, latency_ms, presses}]` mới nhất trước. Một dòng = một thao tác: `label` = tên thao tác ("Đặt 24°C"), `key` = các nút đã phát, cách nhau dấu phẩy, `presses` = số lần phát. `source`: `web` (bấm nút), `voice` (giọng nói), `typed` (gõ lệnh), `cli` (lệnh `ir`). `status`: `ok, offline, timeout, error, not_understood` (câu không hiểu: `source` là `voice`/`typed`, có `text`) | — |
| GET | `/voice` | — | `{enabled, sensitivity, default_room_id, module: ok\|missing, nlu: ok\|off\|missing}` | — |
| POST | `/voice` | `{enabled?, sensitivity?, default_room_id?}` (`default_room_id`: id phòng có thật hoặc `null`). `enabled` chỉ áp dụng cho micro ESP32-S3 | như GET | 400 `sensitivity`, 400 `default_room` |
| POST | `/voice/text` | `{text, source: typed\|voice, device_id?}`: câu từ ô Gõ lệnh. `device_id` = thiết bị đang mở, được chọn khi câu khớp nhiều thiết bị | `{ok, text, source, msg, device_id?, device_name?, label?, status?}` (cũng gửi sự kiện `voice`) | 400 `text` |
| GET | `/timers` | — | hẹn giờ một lần đang chờ `[{id, device_id, device_name, room_name, action: on\|off, due_at, created_at, source, text}]` | — |
| DELETE | `/timers/<id>` | — | `{ok}`: hủy hẹn giờ | 404 `not_found` |

### Thao tác (`POST /devices/{id}/action`)

| `action` | `value` | Loại thiết bị | Nút được phát |
|---|---|---|---|
| `power` | `on` \| `off` \| `toggle` | mọi loại | `power_on`/`power_off` nếu đã học, không thì `power` |
| `temp` | 16–30 | điều hòa | `temp_up`/`temp_down` × số độ chênh |
| `mode` | `cool` \| `heat` \| `dry` \| `fan` | điều hòa | `mode_<id>` nếu có, không thì `mode` lặp tới khi vòng tới chế độ đó |
| `fan` | `auto` \| `1` \| `2` \| `3` | điều hòa | `fan_<id>` nếu có, không thì `fan_speed` lặp |
| `volume` | 0–100 | tivi, máy chiếu | `vol_up`/`vol_down` × chênh lệch (tối đa 50) |
| `channel` | 1–9999 | tivi | `num_0`…`num_9` nếu đã học đủ, không thì `ch_up`/`ch_down` |
| `input` | tên trong `inputs` | tivi, máy chiếu | `src_<tên>` nếu có, không thì `source` lặp |
| `mute` / `freeze` / `blank` | `true` \| `false` \| `toggle` | tivi / máy chiếu | `mute` / `freeze` / `blank` (chỉ khi khác trạng thái hiện tại) |
| `key` | mã nút | mọi loại | đúng nút đó (điều hướng `up, down, left, right, ok, back, home`, nút tự học `custom_N`) |

**Trạng thái ước tính** (`state`, bảng `device_state`): `{power, temp, mode, fan, volume, channel, input, mute, freeze, blank}`. IR không báo ngược nên bộ trung tâm tự cập nhật sau mỗi lần phát thành công; trường không dùng cho loại thiết bị đó là `null`. Mặc định: điều hòa 25°C, làm mát, gió tự động; tivi âm lượng 15, kênh 1, nguồn vào TV; máy chiếu âm lượng 10, HDMI 1.

### Hộp chờ tín hiệu (`captures`)

Tín hiệu thu được nhưng chưa gắn với nút nào (thay cho thư mục `temp/` = phân tích được, `temp2/` = chưa phân tích được). Một tín hiệu: `{id, at, name, kind: protocol|raw, protocol, value, address, command, bits, carrier_khz, match_pct, code_key, status: moi|da_gan|bo_qua, command_id, source: web|cli|import, raw_len, goi_y}`. `goi_y` = gợi ý từ thư viện mã `irhub/ir_library.py`: `{brand, type, type_label, key, label, text}` (ví dụ `text: "Tivi LG · Âm lượng +"`) hoặc `null`. Gán vào một nút đã có ĐÚNG mã này thì được coi là dùng lại (không báo 409). `code_key` là mã chuẩn, xem `docs/giao-tiep-thiet-bi.md` §3.3.

| Method | Đường dẫn | Body / Query | Kết quả | Lỗi |
|---|---|---|---|---|
| POST | `/captures/listen` | `{name?, source?, force?}` | `{session, captures, timeout_s}`. Thu 3 lần như `/learn`, xong tự lưu vào Hộp chờ (tên trống → `tam_<giờ>`) | 409 `receiver_busy`, 503 `ir_receiver` |
| GET | `/captures/listen/{session}` | — | như `GET /learn/{session}`, thêm `capture` (tín hiệu vừa lưu) và `duplicates: {commands: [{id, label, device, room}], captures: [{id, name}]}` (cùng `code_key`) khi `state = done` | 404 |
| DELETE | `/captures/listen/{session}` | — | `{ok}` | — |
| GET | `/captures` | `?status=moi` (mặc định) `\|da_gan\|bo_qua\|all` | danh sách tín hiệu, mới nhất trước, tối đa 500, không kèm `raw`; tín hiệu `moi` kèm `duplicates` | 400 `status` |
| GET | `/captures/{id}` | — | tín hiệu kèm `raw` | 404 |
| PATCH | `/captures/{id}` | `{name?, status?: moi\|bo_qua}` | tín hiệu | 400, 404 |
| DELETE | `/captures/{id}` | — | `{ok}` | 404 |
| POST | `/captures/{id}/test` | `{slave_id}` | `{status:"ok", latency_ms}` phát thử qua bộ phát đó | như `/send`, 404 `slave` |
| POST | `/captures/{id}/assign` | `{device_id, key, label, replace?}` | `{id, device_id, key, label, library}`; tín hiệu chuyển `da_gan`, nút nhận `code_key`. `library` = `{brand, type_label, added: [tên nút]}` khi mã khớp một nút trong thư viện (`irhub/ir_library.py`): các nút còn thiếu của thiết bị được điền bằng mã cùng hãng, không ghi đè nút đã có; `null` khi không khớp, thiết bị khác loại hoặc đã có mã của điều khiển khác | 400 `key`/`label`, 404, 409 `exists`, 409 `label_exists` |
| POST | `/captures/{id}/link` | `{command_id}` | `{id, status:"da_gan"}`. **Dùng lại nút cũ**: tín hiệu trùng mã nút đó (có trong `duplicates.commands`) → đánh dấu đã gán vào nút đó, không tạo nút mới | 400, 404, 409 `not_same` |
| POST | `/captures/import` | `{records: [...]}` (1–500 bản ghi file JSON của `temp/`, `temp2/`: `ten, raw, giao_thuc?, …`) | `{created, skipped, errors: [{index, message}]}`. Phân tích lại từ `raw`; bản ghi trùng tên và `code_key` bị bỏ qua nên nhập lại không nhân đôi | 400 `records` |

`decoded` = `{protocol, value, address, command, bits}` hoặc `null` (lưu RAW). `protocol`: `NEC`, `SAMSUNG`, `SONY`, `PANASONIC`.

**Chọn bộ phát khi gửi lệnh:** `devices.slave_id` nếu có; nếu không, bộ phát trong phòng của thiết bị, ưu tiên bộ đang hoạt động rồi bộ thấy gần nhất.

**So trùng tên** (phòng, thiết bị trong phòng, nút trong thiết bị) không phân biệt hoa thường, kể cả chữ có dấu.

Mã nút chuẩn (`key`, danh sách đầy đủ trong `/controls`): `power, power_on, power_off, temp_up, temp_down, mode, fan_speed, mode_<id>, fan_<id>, vol_up, vol_down, ch_up, ch_down, num_0…num_9, mute, source, src_<tên>, up, down, left, right, ok, back, home, freeze, blank`. Nút tự học: `custom_1`, `custom_2`, …

## Sự kiện SSE (`GET /events`)

| Sự kiện | Dữ liệu | Khi nào |
|---|---|---|
| `slave` | một bộ phát (như `/slaves`) | bộ phát kết nối, mất kết nối, gửi status |
| `history` | một dòng lịch sử | sau mỗi thao tác (bấm nút, giọng nói, gõ lệnh, `ir`) và mỗi câu không hiểu |
| `voice` | `{state:"listening"}`, `{state:"processing", text}` (module đã nghe ra chữ, đang phát) hoặc `{state:"result", text, source, ok, msg, device_id?, label?, status?, client?}` | module giọng nói nghe / có kết quả; câu gửi qua `/voice/text` (`client` = `X-Client-Id` của máy gửi) |
| `timers` | `{}` | danh sách hẹn giờ vừa đổi (thêm, hủy, đã chạy): tải lại `GET /timers` |
| `device_state` | `{device_id, state}` | trạng thái ước tính đổi |
| `capture` | một tín hiệu (như `/captures`) kèm `duplicates` | vừa lưu một tín hiệu vào Hộp chờ |
| `changed` | `{path, client}` | một máy vừa đổi cấu hình (POST/PUT/PATCH/DELETE thành công, trừ gửi lệnh, thao tác, gõ lệnh, chỉnh trạng thái, học mã). `client` = header `X-Client-Id` của máy đó, để nó tự bỏ qua |

## Chỉ có ở chế độ giả lập (`IRHUB_SIMULATE=1`)

| Method | Đường dẫn | Body | Tác dụng |
|---|---|---|---|
| POST | `/dev/voice` | `{text}` | giả lập module giọng nói nghe được câu này |
| POST | `/dev/slaves/{id}` | `{online}` | bật/tắt một bộ phát giả |
| POST | `/dev/sim` | `{ir: ok\|mismatch\|timeout, ack: ok\|fail, voice_module: true\|false}` | đổi hành vi mắt thu, ACK, module giọng nói |

Xem ví dụ chạy được trong `dev.http`.
