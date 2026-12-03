# IR Hub – điều khiển hồng ngoại bằng web và giọng nói

Bộ trung tâm trên **Raspberry Pi 4B** điều khiển tivi, điều hòa, máy chiếu và thiết bị hồng ngoại khác bằng giao diện
web, giọng nói tiếng Việt (micro **ESP32-S3**) hoặc câu gõ. Pi tự học mã từ remote gốc, phát lệnh qua mắt phát của
chính nó hoặc qua bộ phát **ESP8266** đặt ở phòng khác. Nhận dạng giọng nói và hiểu câu chạy ngay trên Pi: hệ thống
cần Wi-Fi nội bộ nhưng **không cần Internet**, không gọi dịch vụ đám mây nào.

Báo cáo tóm tắt (luồng hoạt động chi tiết, sơ đồ): https://claude.ai/artifact/NHtoA8yTTD9LbbGqF1w4oL

## Phần cứng

| Thiết bị | Vai trò | Đấu nối |
|---|---|---|
| Raspberry Pi 4B (`irpi`, 192.168.0.105 cố định) | Bộ trung tâm: web, CSDL, hiểu câu, nhận dạng giọng nói, MQTT | Nguồn lưới, adapter USB-C 5,1 V 3 A |
| Mắt thu VS1838B | Thu remote gốc khi học lệnh | VCC → chân 1 (3,3 V), GND → chân 9, OUT → chân 11 (GPIO17) |
| Mắt phát 360° | Phát IR cho thiết bị cùng phòng với Pi | VCC → chân 2 (5 V), GND → chân 14, SND → chân 12 (GPIO18) |
| ESP8266 NodeMCU + mạch phát V1221 | Bộ phát IR ở phòng khác, nhận lệnh qua MQTT | DAT → D2 (GPIO4), VCC → VBUS 5 V, GND → G |
| ESP32-S3 + micro INMP441 | Micro nhấn-để-nói, gửi tiếng về Pi | SCK → GPIO4, WS → GPIO5, SD → GPIO6, L/R → GND, VDD → 3V3; nút nói GPIO7 ↔ GND |

Hai ESP chạy pin: 2 × 18650 mắc **song song**, sạc TP4056 USB-C (loại có mạch bảo vệ), mạch tăng áp lên 5 V.

## Kết nối

```
Điện thoại / laptop ──HTTP + SSE :8000──▶ irhub ──/dev/lirc──▶ mắt thu GPIO17, mắt phát GPIO18
                                            ▲
ESP32-S3 ──WebSocket :8765──▶ irhub-voice ──┤ MQTT :1883 (Mosquitto)
          ◀── TEXT / ERR ──                 │
ESP8266 ◀──────────── MQTT cmd / ack ───────┘
```

Tất cả chạy trên Pi: `irhub` (Flask + waitress, cổng 8000), `irhub-voice` (`backend/voice_service.py`, cổng 8765),
Mosquitto (cổng 1883, bắt buộc tài khoản). Topic MQTT: `irhub/slave/<id>/{status,cmd,ack,identify}` cho ESP8266,
`irhub/voice/{status,listening,result,config}` cho giọng nói.

## Luồng hoạt động

**Học lệnh.** Bấm Học trên web → bấm remote 3 lần vào mắt thu trong 15 s → 3 lần khớp từ 90 % thì giải mã
(NEC, SAMSUNG, SONY, PANASONIC; không giải được thì giữ RAW) → Lưu. Tivi, máy chiếu thuộc 8 họ mã trong thư viện
(LG, Samsung, Sony, Toshiba, Sanyo; Epson, InFocus, Sony) được điền sẵn các nút còn lại. Điều hòa Panasonic chỉ cần
1 nút: `ac_codec` dựng mã cho mọi trạng thái (nguồn, chế độ, 16–30 °C, gió).

**Điều khiển.** Web, giọng nói, câu gõ, hẹn giờ và lệnh `ir` đều đi qua `Hub.deliver`: từ trạng thái ước tính tính ra
các nút cần bấm → chọn bộ phát của thiết bị (hoặc của phòng) → phát qua mắt phát trên Pi (LIRC, tự dò thiết bị; hiện là `/dev/lirc0`, mắt thu là `/dev/lirc1`), hoặc gửi MQTT cho ESP8266
và chờ xác nhận tối đa 3 s → ghi lịch sử, đẩy kết quả lên web qua SSE.

**Giọng nói.**
1. ESP32-S3: giữ nút → `START`, gói PCM 16 kHz 16 bit 320 byte mỗi 10 ms (đã khử ồn WebRTC NSx), thả → `STOP`.
2. `irhub-voice`: gom tối đa 10 s, bỏ lượt dưới 0,3 s hoặc không có tiếng, nhận dạng bằng sherpa-onnx + Zipformer-30M
   (0,1–0,8 s), trả `TEXT:<câu>` hoặc `ERR:…` cho ESP32-S3, gửi câu qua MQTT `irhub/voice/result`.
3. `irhub`: thêm dấu, đổi số đọc bằng chữ, chốt an toàn (phủ định, câu hỏi, kể lại, giờ đồng hồ không phát), mô hình
   TF-IDF + LinearSVC 24 ý định + luật, chọn thiết bị theo phòng → phát như trên. Câu có "sau 30 phút" thành hẹn giờ.
   Không chắc thì hỏi lại, không phát.

## Cài trên Pi (Raspberry Pi OS Trixie, tài khoản `ir`)

```bash
cd ~/ir-control
bash deploy/install_pi.sh       # driver IR, Mosquitto, backend/.venv, .env (PIN, tài khoản MQTT), lệnh ir, dịch vụ irhub
bash deploy/install_voice.sh    # sherpa-onnx, mô hình Zipformer vào ~/models, thử bộ hiểu câu, dịch vụ irhub-voice
```

Firmware (PlatformIO có sẵn ở `~/.platformio`, cắm board vào Pi qua USB):

```bash
cd firmware/esp8266-irhub && ~/.platformio/penv/bin/pio run -e nodemcuv2 -t upload   # include/secrets.h: Wi-Fi, IP Pi, MQTT
cd firmware/esp32s3-edge && ~/.platformio/penv/bin/pio run -t upload                 # include/config.h: Wi-Fi, WS_HOST = IP Pi
```

`secrets.h`, `config.h`, `backend/.env` chứa mật khẩu, không đưa lên git; tạo từ các file `*.example` cùng thư mục.
Đổi mạng Wi-Fi thì phải sửa Wi-Fi của Pi, hai file trên rồi nạp lại hai ESP. Chi tiết từng board: README trong
`firmware/esp8266-irhub/` và `firmware/esp32s3-edge/`.

## Vận hành

- Giao diện: `http://192.168.0.105:8000` (đăng nhập bằng PIN; sai 5 lần khóa 60 s). Bảng điều khiển, Lịch sử lệnh,
  Thêm thiết bị, Cài đặt (phòng, bộ phát, Hộp chờ, giọng nói, sao lưu).
- Dịch vụ: `systemctl status irhub irhub-voice mosquitto`; log: `journalctl -u irhub -u irhub-voice -f`.
- Sửa code backend xong: `sudo systemctl restart irhub` (hoặc `irhub-voice`).
- ESP8266 gửi trạng thái 30 s một lần; im quá 90 s thì bị đánh dấu mất kết nối và lệnh tới nó báo `offline`.

## Lệnh `ir`

`install_pi.sh` thêm `alias ir="~/ir-control/backend/.venv/bin/python ~/ir-control/backend/tools/ir_cli.py"`; lệnh gọi
API của `irhub` đang chạy, dùng chung CSDL với web.

| Lệnh | Tác dụng |
|---|---|
| `ir kiemtra` | backend, MQTT, mắt thu, bộ phát tại Pi, các ESP8266 online |
| `ir hoc [ten]` | bấm remote 3 lần → tín hiệu vào Hộp chờ |
| `ir hoc --gan "phong khach/dieu hoa/bat"` | bấm 3 lần → lưu thẳng thành nút |
| `ir ds` | nút đã lưu + tín hiệu trong Hộp chờ |
| `ir phat "phong khach/tivi/am luong +" [--qua pi-local\|esp-xxxx] [--lap 5 --cach 300]` | phát một nút |
| `ir phat-tam <id> --qua pi-local` | phát thử tín hiệu trong Hộp chờ |
| `ir gan <id> "phong/thiet bi/nut"` · `ir dunglai <id>` | gán tín hiệu thành nút · dùng lại nút cũ trùng mã |
| `ir xuat [thu_muc]` · `ir nhap <thu_muc>` | xuất/nhập Hộp chờ dạng JSON: `temp/` (giải mã được), `temp2/` (RAW) |

## Cấu hình (`backend/.env`)

| Biến | Ý nghĩa |
|---|---|
| `IRHUB_SIMULATE` | `0` trên Pi (phần cứng thật); `1` (mặc định khi thiếu) = giả lập, có dữ liệu mẫu |
| `IRHUB_PIN` | mã PIN đăng nhập web và API |
| `MQTT_HOST`, `MQTT_USER`, `MQTT_PASS` | tài khoản Mosquitto, phải khớp `secrets.h` của ESP8266 |
| `AC_REPEAT`, `ACK_TIMEOUT_S` | số lần phát lặp mã điều hòa (Pi đang đặt 5), thời gian chờ xác nhận (3 s) |
| `LEARN_CAPTURES`, `LEARN_TIMEOUT_S`, `LEARN_MIN_MATCH` | học mã: 3 lần, 15 s, khớp 90 % |
| `IRHUB_BACKUP_KEEP` | số bản sao lưu CSDL tự động giữ lại (7) |
| `SHERPA_MODEL`, `VOICE_LEVEL`, `VOICE_WS_PORT`, `VOICE_WS_GAIN` | giọng nói: thư mục mô hình, ngưỡng tiếng nói (400), cổng 8765, khuếch đại (2) |

Danh sách đầy đủ và giá trị mặc định: `backend/.env.example`, `backend/irhub/config.py`.

## Cơ sở dữ liệu

`backend/data/irhub.db`, SQLite phiên bản lược đồ **8** (`PRAGMA user_version`), chế độ WAL, 11 bảng: `rooms`,
`device_types`, `slaves`, `devices`, `commands`, `captures`, `device_state`, `ui_order`, `history`, `timers`,
`settings`. Lịch sử giữ 90 ngày. Sao lưu tự động mỗi ngày vào `backend/data/backups/`; tải và khôi phục trên trang
Cài đặt. Đổi lược đồ: sửa `schema.sql`, tăng `LATEST` và thêm bước trong `migrations.py` (tự sao lưu trước khi nâng cấp).

## Cấu trúc thư mục

```
ir-control/
├─ backend/
│  ├─ app.py                 irhub: python app.py
│  ├─ voice_service.py       irhub-voice: WebSocket :8765, sherpa-onnx, MQTT
│  ├─ requirements.txt       flask, paho-mqtt, waitress · requirements-voice.txt: sherpa-onnx, websockets · requirements-dev.txt: + pytest
│  ├─ irhub/
│  │  ├─ lirc_dev.py, ir_receiver.py, ir_frames.py, ir_decode.py, ir_sender.py   thu, chuẩn hóa, giải mã, phát IR tại Pi
│  │  ├─ ma_chuan.py, ir_library.py, ac_codec.py, captures.py                     mã chuẩn, thư viện mã, mã điều hòa, Hộp chờ
│  │  ├─ hub.py, actions.py, learn.py, transport.py, timers.py, voice.py          điều phối, kế hoạch phát, học mã, MQTT, hẹn giờ, hiểu câu
│  │  ├─ nlu/                mô hình ý định intent_model.json (323 KB), luật, số, thêm dấu, bóc thực thể
│  │  ├─ schema.sql, migrations.py, db.py, backup.py, seed.py                     CSDL, nâng cấp, sao lưu, dữ liệu giả lập
│  │  └─ api.py, auth.py, events.py, config.py                                    REST API, PIN, SSE, cấu hình
│  ├─ tools/                 ir_cli.py (lệnh ir), fake_esp.py (ESP8266 giả để thử không cần phần cứng)
│  ├─ tests/                 pytest (329 bài), không cần phần cứng
│  └─ data/                  irhub.db, backups/
├─ web/                      HTML/CSS/JS thuần do irhub phục vụ: index.html, css/, icons/, js/ (pages/home, history, add, settings)
├─ firmware/
│  ├─ esp8266-irhub/         bộ phát IR: MQTT, IRremoteESP8266, nạp qua USB hoặc Wi-Fi (OTA)
│  └─ esp32s3-edge/          micro: I2S INMP441, khử ồn WebRTC NSx (lib/webrtc_nsx, BSD), WebSocket
├─ nlu/                      huấn luyện mô hình hiểu câu (scikit-learn, ~/venv-train) → backend/irhub/nlu/intent_model.json
├─ docs/                     api.md (REST API), giao-tiep-thiet-bi.md (MQTT, mắt thu/phát), giong-noi.md (giọng nói)
└─ deploy/                   install_pi.sh, install_voice.sh, irhub.service, irhub-voice.service, mosquitto-irhub.conf, config-txt.snippet
```

## Phát triển và kiểm thử

```bash
cd backend
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
IRHUB_SIMULATE=1 python app.py     # không cần phần cứng, có dữ liệu mẫu → http://localhost:8000
python -m pytest -q                # 329 kiểm thử
```

Huấn luyện lại bộ hiểu câu: `nlu/README.md`. Mô hình nhận dạng Zipformer-30M-RNNT-6000h của hynt, giấy phép
CC BY-NC-ND 4.0: chỉ dùng phi thương mại, phải ghi nguồn.
