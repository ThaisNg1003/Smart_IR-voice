# ir-control – IR Voice

Bộ trung tâm điều khiển hồng ngoại trên **Raspberry Pi 4B**: Flask (waitress, cổng 8000), REST API, SQLite, MQTT tới các **ESP8266** phát IR ở từng phòng, mắt thu IR (GPIO17) để học mã, module phát 360° (GPIO18), micro di động **ESP32-S3** (Wi-Fi, WebSocket :8765) để ra lệnh giọng nói, gõ lệnh. Tín hiệu đầu tiên của tivi khớp thư viện mã thì các nút còn lại được điền sẵn. Giao diện web theo thiết kế "Giao diện điều khiển IR – Nhận dạng giọng nói": Bảng điều khiển, Lịch sử lệnh, Thêm thiết bị, Cài đặt.

```
ir-control/
├─ backend/
│  ├─ app.py                 chạy: python app.py
│  ├─ .env.example           mẫu cấu hình → copy thành .env
│  ├─ requirements.txt       flask, paho-mqtt, waitress (requirements-dev.txt: + pytest)
│  ├─ irhub/
│  │  ├─ lirc_dev.py, ir_receiver.py, ir_frames.py, ir_decode.py, ir_sender.py   phần cứng IR (thu, chuẩn hóa, giải mã, phát tại Pi)
│  │  ├─ schema.sql, migrations.py, db.py, backup.py                              CSDL SQLite v7, nâng cấp, sao lưu
│  │  ├─ ma_chuan.py, ir_library.py, captures.py, seed.py                         mã chuẩn, thư viện mã, Hộp chờ, dữ liệu giả lập
│  │  ├─ config.py, hub.py, actions.py, learn.py, transport.py, voice.py          điều phối: thao tác → các lần phát + trạng thái, học mã, MQTT, hiểu câu
│  │  └─ api.py, auth.py, events.py                                               REST API, mã PIN, sự kiện SSE
│  ├─ tools/                 ir_cli.py (lệnh `ir`), fake_esp.py (ESP8266 giả qua MQTT thật)
│  └─ tests/                 pytest, không cần phần cứng
├─ web/                      HTML/CSS/JS thuần, backend phục vụ trực tiếp
│  ├─ index.html, css/style.css, manifest.webmanifest, icons/
│  └─ js/                    main.js, api.js, state.js, util.js, voice.js, learn.js
│     └─ pages/              home.js (Bảng điều khiển), history.js, add.js (Thêm/Sửa thiết bị), settings.js (Cài đặt, Hộp chờ)
├─ docs/                     api.md (REST API), giao-tiep-thiet-bi.md (MQTT cho ESP8266 + module giọng nói, mắt thu IR)
├─ deploy/                   install_pi.sh, irhub.service, mosquitto-irhub.conf, config-txt.snippet
└─ dev.http                  gọi thử API trong VS Code (REST Client)
```

## Chạy

```bash
cd backend
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python app.py              # IRHUB_SIMULATE=1 (mặc định): không cần phần cứng, có dữ liệu mẫu → http://localhost:8000
python -m pytest -q        # kiểm thử
```

Trên Pi: `bash deploy/install_pi.sh` (driver IR, apt, venv, `.env`, Mosquitto, lệnh `ir`, dịch vụ `irhub`). Sửa code xong: `sudo systemctl restart irhub`, log: `journalctl -u irhub -f`.

**Giọng nói offline** (micro ESP32-S3, nhận dạng trên Pi, hẹn giờ bằng lời): [docs/giong-noi.md](docs/giong-noi.md), cài bằng `bash deploy/install_voice.sh`. Huấn luyện lại bộ hiểu câu: [nlu/README.md](nlu/README.md).

Không có micro trên Pi hay trên trình duyệt: giọng nói chỉ đi từ ESP32-S3; ô Gõ lệnh dùng cùng bộ hiểu câu.

## Lệnh `ir`

`alias ir="python3 ~/ir-control/backend/tools/ir_cli.py"` · gọi API của backend đang chạy, dùng chung CSDL với web.

| Lệnh | Tác dụng |
|---|---|
| `ir kiemtra` | backend, MQTT, mắt thu, bộ phát tại Pi, các ESP8266 online |
| `ir hoc [ten]` | bấm remote 3 lần → tín hiệu vào Hộp chờ |
| `ir hoc --gan "phong khach/dieu hoa/bat"` | bấm 3 lần → lưu thẳng thành nút |
| `ir ds` | nút đã lưu + tín hiệu trong Hộp chờ |
| `ir phat "phong khach/tivi/am luong +" [--qua pi-local\|esp-xxxx] [--lap 5 --cach 300]` | phát một nút |
| `ir phat-tam <id> --qua pi-local` | phát thử tín hiệu trong Hộp chờ |
| `ir gan <id> "phong/thiet bi/nut"` · `ir dunglai <id>` | gán tín hiệu thành nút · dùng lại nút cũ trùng mã |
| `ir xuat [thu_muc]` · `ir nhap <thu_muc>` | xuất/nhập Hộp chờ dạng JSON `temp/` (phân tích được), `temp2/` (RAW) |

## Cơ sở dữ liệu

`backend/data/irhub.db`, phiên bản lược đồ trong `PRAGMA user_version` (hiện tại **7**). Sao lưu tự động hằng ngày ở `backend/data/backups/` (giữ `IRHUB_BACKUP_KEEP` bản); trước mỗi lần nâng cấp lược đồ có bản `irhub.db.bak-v<cũ>-<giờ>`. Đổi lược đồ: sửa `schema.sql`, tăng `LATEST`, thêm bước vào `STEPS` trong `migrations.py`.

| Phiên bản | Thay đổi |
|---|---|
| 2 | nhiều bộ phát mỗi phòng, `devices.slave_id`, bảng `device_types`, tên không trùng, lịch sử tự dọn |
| 3 | ngữ cảnh, hẹn giờ (bỏ ở v7) |
| 4 | dựng lại bảng `rooms` |
| 5 | `device_state`, `ui_order` |
| 6 | Hộp chờ `captures`, `commands.code_key`, `slaves.kind` (pi-local), `history.source = cli` |
| 7 | giao diện IR Voice: bỏ `scenes`, `scene_steps`, `schedules`, `schedule_runs`; 4 loại thiết bị (`fan` → `other`); `device_state` đủ trạng thái (nguồn, nhiệt độ, chế độ, gió, âm lượng, kênh, nguồn vào, tắt tiếng, dừng hình, tắt hình); `history`: một dòng mỗi thao tác, `source = typed` (gõ lệnh), cột `presses` |
| 8 | bảng `timers`: hẹn giờ một lần bằng giọng nói / gõ lệnh |
