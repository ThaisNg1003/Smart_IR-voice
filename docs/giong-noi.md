# Điều khiển bằng giọng nói (offline)

Nhấn giữ nút trên micro ESP32-S3 → nói → thả nút → Pi nhận dạng, hiểu câu → phát IR qua mắt phát của Pi hoặc ESP8266.
Ô gõ lệnh trên web dùng cùng bộ hiểu câu và không cần micro.

```
ESP32-S3 + INMP441 ──Wi-Fi, WebSocket :8765──▶ voice_service.py (Zipformer) ──MQTT──▶ irhub (hiểu câu)
                                                                                         ├─▶ mắt phát Pi (GPIO18)
                                                                                         └─▶ ESP8266 (MQTT) ─▶ mắt phát
```

## Cài

Micro là **ESP32-S3 + INMP441 (micro di động)**: firmware Edge Node trên ESP32-S3 thu tiếng, giảm ồn, gửi qua Wi-Fi
tới Pi bằng WebSocket (`ws://192.168.0.105:8765/`). Pi không gắn micro.

```bash
cd ~/ir-control && bash deploy/install_voice.sh
```

Giao thức (đo từ thiết bị thật 28/11/2026): nhấn nút → chữ `START`, trong lúc giữ → gói nhị phân 320 byte (10 ms PCM
16 kHz 16-bit mono), thả → chữ `STOP`. Mất `STOP` thì ngừng nhận gói 1 giây là coi như đã thả. ESP gửi ping 15 giây
một lần; Pi ping 30 giây một lần, chờ pong tối đa 60 giây.

## Thử từng phần

```bash
cd ~/ir-control/backend
.venv/bin/python voice_service.py --file cau.wav     # nhận dạng file WAV 16 kHz mono, in chữ, KHÔNG phát lệnh
journalctl -u irhub-voice -u irhub -f                # micro nối/ngắt, nghe được gì, hiểu thành gì
```

Lưu mỗi câu từ ESP ra WAV để nghe lại: đặt `VOICE_WS_DUMP=~/esp-wav` trong `backend/.env` rồi khởi động lại dịch vụ.

## Câu nói được

| Câu | Kết quả |
|---|---|
| bật / tắt điều hòa, tắt hết thiết bị | bật, tắt |
| điều hòa hai lăm độ | đặt 25°C, kèm bật máy |
| mát hơn · ấm hơn · giảm 2 độ | ±1 hoặc đúng số độ (máy phải đang bật) |
| điều hòa gió mạnh · chế độ hút ẩm | đổi gió, chế độ |
| tăng âm lượng tivi · kênh 12 · tắt tiếng tivi | 3 nấc mặc định (tối đa 10) · kênh · tắt tiếng |
| tắt điều hòa sau 30 phút | hẹn giờ một lần, hiện trên web |
| hủy hẹn giờ điều hòa | hủy |
| điều hòa đang bao nhiêu độ | chỉ trả lời, không phát |

Không phát khi: câu hỏi, phủ định, kể lại, có điều kiện hoặc giờ đồng hồ, phòng không có trong nhà, câu có từ lạ,
hai thiết bị cùng khớp. Muốn bật/tắt thì nói gọn: động từ + tên thiết bị.

Nút được điền từ thư viện mã (tivi LG, Samsung, Sony, Toshiba, Sanyo; máy chiếu Epson, Sony, InFocus: xem
`backend/irhub/ir_library.py`, mã đối chiếu giữa hai kho irdb và Flipper-IRDB) dùng khóa nút chuẩn
nên nói được ngay như nút đã học.

## Cấu hình (`backend/.env`, sửa xong: `sudo systemctl restart irhub irhub-voice`)

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `VOICE_NLU` | 1 | 0 = chỉ từ khóa + chốt an toàn |
| `SHERPA_MODEL` | `~/models/zipformer-vi-30M-int8` | thư mục mô hình nhận dạng |
| `VOICE_LEVEL` | 400 | mức âm tối thiểu coi là tiếng nói (sau khuếch đại) |
| `VOICE_WS_PORT` | 8765 | cổng WebSocket cho ESP32-S3 |
| `VOICE_WS_RATE` | 16000 | tần số mẫu ESP gửi |
| `VOICE_WS_GAIN` | 2 | khuếch đại tiếng từ ESP (sau giảm ồn NSx tiếng nói chỉ 300–650) |
| `VOICE_WS_MAX_S` | 10 | giữ nút lâu hơn thì chỉ lấy ngần này giây |
| `VOICE_WS_DUMP` | trống | thư mục lưu mỗi câu ra WAV để kiểm tra |
| `VOICE_REPEAT_GAP_MS` | 350 | nghỉ giữa hai lần phát (như `ACTION_GAP_MS`, áp dụng cả nút trên web) |

## Dùng thật lần đầu (28/11/2026)

20 lần nhấn nút trên ESP32-S3: 12 lần hiểu và phát đúng, 4 lần hỏi lại (1 lần nghe "bật" thành "bạch"), 4 lần chạm
nút quá nhanh, **0 phát nhầm**. Nhận dạng 0,1–0,8 giây mỗi câu.

## Vì sao sherpa-onnx

Đo trên Pi 4 này ngày 23/11/2026 bằng giọng đọc tổng hợp: Zipformer 30M giải mã nhanh gấp khoảng 25 lần Vosk small
vn 0.4 (0,12 so với 3,2 lần độ dài tiếng nói) và đúng nguyên câu 42/60 file so với 1/60. Vosk đã được bỏ khỏi dự án.

Mô hình: **Zipformer-30M-RNNT-6000h của hynt**, https://huggingface.co/hynt/Zipformer-30M-RNNT-6000h,
giấy phép **CC BY-NC-ND 4.0**: chỉ phi thương mại và phải ghi nguồn (kể cả trong báo cáo đồ án).

## Lỗi thường gặp

| Hiện tượng | Cách xử lý |
|---|---|
| Web báo "Micro chưa nối" | `systemctl status irhub-voice`; log có "Micro ESP32-S3 đã nối" chưa; ESP đúng Wi-Fi 2,4 GHz và IP Pi |
| Log "ngắt … (ConnectionClosedError)" liên tục | ESP mất Wi-Fi hoặc nguồn yếu; ESP tự nối lại sau 2 giây |
| "Không nghe thấy gì" dù đã nói | log ghi mức lớn nhất và ngưỡng: hạ `VOICE_LEVEL` (vd 250) hoặc tăng `VOICE_WS_GAIN`, nói gần hơn |
| Nghe sai chữ | nói gần micro hơn, giữ nút đủ lâu, giảm tiếng quạt/tivi |
| "Chưa chắc ý bạn…" | nói gọn lại, bỏ từ thừa |
| Nói "bật tivi" mà tivi tắt | remote chỉ có nút Nguồn luân phiên; học nút Bật và Tắt riêng nếu có |
| Hiểu đúng, web báo đã phát mà máy không nhận | lỗi tầm phát IR, không phải giọng nói |
