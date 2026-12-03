# Edge Node — ESP32-S3 + INMP441 + WebRTC NSx + WebSocket

Firmware thu âm push-to-talk: đọc micro INMP441 qua I2S (16 kHz / 16-bit / mono),
khử nhiễu bằng **WebRTC fixed-point Noise Suppression (`WebRtcNsx_Process`)**, rồi
stream qua **WebSocket** tới Raspberry Pi.

## Cấu trúc

```
edge_node/
├── platformio.ini
├── include/config.h          ← Wi-Fi, IP Pi, chân GPIO, gain, mức khử nhiễu
├── src/
│   ├── main.cpp              ← setup(): tạo hàng đợi + 2 task, in thống kê
│   ├── audio_task.cpp        ← Task 1: nút + I2S + NSx  (core 1, ưu tiên 10)
│   ├── net_task.cpp          ← Task 2: Wi-Fi + WebSocket (core 0, ưu tiên 5)
│   ├── i2s_mic.{h,cpp}       ← driver INMP441 (IDF 4.4 và IDF 5)
│   ├── noise_suppressor.{h,cpp} ← bọc WebRtcNsx
│   └── app.h                 ← kiểu bản tin hàng đợi, thống kê
└── lib/webrtc_nsx/           ← mã WebRTC NSx tối thiểu (BSD), đã vá cho Xtensa
```

Phía Pi nhận tiếng là `backend/voice_service.py` (dịch vụ `irhub-voice`, cổng 8765), xem `docs/giong-noi.md`.

## Nối dây

| INMP441 | ESP32-S3 | | Nút PTT | ESP32-S3 |
|---|---|---|---|---|
| VDD | 3V3 | | chân 1 | GPIO7 |
| GND | GND | | chân 2 | GND |
| SCK | GPIO4 | | | |
| WS  | GPIO5 | | | |
| SD  | GPIO6 | | | |
| L/R | GND (kênh trái) | | | |

Đổi chân trong `include/config.h`. Tránh GPIO 26–32 (flash), 33–37 (PSRAM Octal trên bản N8R8/N16R8) và 19–20 (USB).

## Luồng xử lý

```
 Task 1 "audio" (core 1)                         Task 2 "net" (core 0)
 ┌─────────────────────────────┐   FreeRTOS    ┌───────────────────────────┐
 │ i2s read 160 mẫu (chặn 10ms)│    queue      │ START → sendTXT("START")  │
 │ → 24bit→16bit, chặn DC      │  (64 khung)   │ AUDIO → sendBIN(320 B)    │──► ws://Pi:8765/
 │ → WebRtcNsx_Process         │ ────────────► │ STOP  → sendTXT("STOP")   │
 │ → nút (debounce 30ms)       │               │ ws.loop(), tự reconnect   │
 └─────────────────────────────┘               └───────────────────────────┘
```

* **Nhịp 10 ms chính xác**: mỗi bộ đệm DMA đúng 160 mẫu, `readFrame()` chặn cho tới khi
  DMA đầy, nên nhịp do clock I2S quyết định chứ không phải `delay()`.
* **Task thu âm không bao giờ bị chặn bởi mạng**: nếu Wi-Fi chậm, hàng đợi đầy thì bỏ
  khung (đếm ở `drop_q`). START/STOP được ưu tiên và tự thử lại nếu hàng đợi đầy.
* **Khử nhiễu luôn "ấm"** (`NS_RUN_WHEN_IDLE=1`): NSx vẫn chạy khi không nhấn nút để
  học sẵn tiếng quạt/điều hòa. Nếu chỉ bật NSx lúc nhấn, ~0,5 s đầu mỗi câu sẽ khử kém.
  Đây là điểm khác so với đặc tả gốc (chỉ đọc I2S khi nhấn); đặt `0` nếu muốn tiết kiệm CPU.
* Mất kết nối giữa lượt nói: phần còn lại bị bỏ, không gửi STOP lẻ; lượt sau gửi START mới.

## Giao thức WebSocket (cho phía Raspberry Pi)

| Thời điểm | Loại frame | Nội dung |
|---|---|---|
| Bắt đầu nhấn giữ | Text | `START` |
| Trong lúc giữ | Binary | PCM int16 little-endian, mono, 16 kHz. Mặc định 320 bytes/gói (10 ms). `WS_FRAMES_PER_PACKET` = N → 320·N bytes/gói |
| Thả nút | Text | `STOP` |

Mỗi lượt nói Pi trả đúng một tin text: `TEXT:<câu>` | `ERR:too_short` | `ERR:empty` | `ERR:stt`; ESP32 in ra
Serial dạng `[net] Server: …`.

## Build & nạp (PlatformIO, chạy trên Pi)

1. `include/config.h` (không đưa lên git) tạo từ `config.h.example`: `WIFI_SSID`, `WIFI_PASSWORD`, `WS_HOST`.
2. Lần nạp đầu, sao lưu flash cũ: `esptool.py --port /dev/ttyACM0 read_flash 0 ALL ~/backup/esp32s3-flash.bin`
3. `cd ~/ir-control/firmware/esp32s3-edge && ~/.platformio/penv/bin/pio run -t upload && ~/.platformio/penv/bin/pio device monitor`
4. Nhấn giữ nút, nói, thả → Serial in `TEXT:…`; muốn nghe lại tiếng thì đặt `VOICE_WS_DUMP` trong `backend/.env`.

Giá trị phải khớp với Pi và phần cứng:

| Hằng số | Giá trị đúng |
|---|---|
| `WS_HOST` / `WS_PORT` / `WS_PATH` | `"192.168.0.105"` / `8765` / `"/"` |
| `AUDIO_SAMPLE_RATE` / `AUDIO_FRAME_SAMPLES` | `16000` / `160` (320 byte) |
| `I2S_PIN_SCK` / `I2S_PIN_WS` / `I2S_PIN_SD` | `4` / `5` / `6` |
| `MIC_USE_RIGHT_CHANNEL` | `0` khi chân L/R của INMP441 nối GND (`1` nếu L/R nối 3V3) |
| `PTT_BUTTON_PIN` | `7` (nút nối GPIO7 ↔ GND) |

`platformio.ini` bật `-DARDUINO_USB_CDC_ON_BOOT=1`: log `Serial` ra cổng USB native (`/dev/ttyACM0`). Không có cờ
này thì log đi ra UART0, phải cắm cổng USB-UART (CH343) của board.

Arduino IDE: chép `lib/webrtc_nsx` vào `Documents/Arduino/libraries/`, cài thư viện
"WebSockets" của Markus Sattler, tạo sketch `edge_node/edge_node.ino` (để trống) và chép
toàn bộ `src/*` + `include/config.h` vào cùng thư mục sketch.

Hỗ trợ cả Arduino-ESP32 2.x (ESP-IDF 4.4, driver I2S cũ) và 3.x (ESP-IDF 5, `i2s_std`).

## Chỉnh tham số & chẩn đoán

Mỗi 5 s Serial in một dòng (số liệu minh họa):

```
[stats] ws=ON talk=0 | cap=1500 queued=320 sent=320 | drop_q=0 drop_net=0 | i2s_err=0 clip=0 | ns avg=900us max=1400us | heap=250000
```

| Hiện tượng | Cách xử lý |
|---|---|
| WAV quá nhỏ tiếng | tăng `MIC_GAIN_BITS` (mỗi bậc +6 dB) |
| `clip` tăng nhiều / tiếng bị rè | giảm `MIC_GAIN_BITS` |
| WAV toàn số 0 | kiểm tra dây SD/WS/SCK; thử `MIC_USE_RIGHT_CHANNEL 1` |
| Giọng bị "méo kim loại" | giảm `NS_POLICY` (2 → 1) |
| Nhiễu quạt còn rõ | tăng `NS_POLICY` lên 3 |
| `drop_q` tăng | Wi-Fi yếu: tăng `WS_FRAMES_PER_PACKET` lên 2–4, hoặc tăng `AUDIO_QUEUE_LEN` |
| `ns max` tiến gần 10000 us | khử nhiễu không kịp nhịp 10 ms — giảm tải CPU hoặc đặt `NS_RUN_WHEN_IDLE 0` |

Đoán lỗi phần cứng:

| Dấu hiệu | Lỗi ở |
|---|---|
| Khởi động lại mỗi 5 s, có `LOI: khoi tao I2S/INMP441 that bai` | Cấu hình I2S / chân micro |
| `cap` tăng ~100/s nhưng Pi trả `ERR:empty` | Micro không ra tiếng: dây SD (GPIO6), SCK (GPIO4), WS (GPIO5), L/R, nguồn 3V3 |
| `i2s_err` tăng | Mất xung I2S, dây SCK/WS lỏng |
| Nhấn nút mà không có `[audio] PTT nhan -> START` | Nút / dây GPIO7 ↔ GND |
| `ws=off` mãi | Sai `WS_HOST`, Wi-Fi, hoặc dịch vụ `irhub-voice` trên Pi chưa chạy |
| `drop_net` tăng khi nói | Wi-Fi yếu |
| Khởi động lại bất chợt khi đang phát Wi-Fi (chạy pin) | Sụt áp nguồn (brownout): pin yếu / mạch tăng áp không đủ dòng |

## Bản quyền

`lib/webrtc_nsx` lấy từ webrtc-audio-processing v0.3 (2016), giấy phép BSD của WebRTC
(xem `lib/webrtc_nsx/LICENSE`, `PATENTS`). Thay đổi duy nhất là thêm nhánh kiến trúc
Xtensa/RISC-V trong `typedefs.h`.
