# Firmware bộ phát IR ESP8266 (NodeMCU)

Nhận lệnh từ Pi qua MQTT và phát IR ở chân **D2 (GPIO4)**. Giao kèo topic: `docs/giao-tiep-thiet-bi.md` mục 1.
Sơ đồ đấu dây: https://claude.ai/artifact/M543edwnAmQVosG4pHNDw9

## Đấu dây

| Module phát | NodeMCU |
|---|---|
| tín hiệu (SND / DAT / S / TXD) | D2 |
| VCC | VV hoặc VU (5 V từ USB); bo không có thì VIN |
| GND | G |
| chân thu của module (REC / RXD) | không nối (ra 5 V) |

Module tự tạo sóng 38 kHz trên bo (có chip 555, chân TXD) → đặt `IR_MODULATION false` trong `include/config.h`.

## Build và nạp

```bash
cd ~/ir-control/firmware/esp8266-irhub
~/.platformio/penv/bin/pio run -e nodemcuv2                 # build
~/.platformio/penv/bin/pio run -e nodemcuv2 -t upload       # nạp qua USB (NodeMCU cắm vào Pi)
~/.platformio/penv/bin/pio device monitor -b 115200         # xem log
IRHUB_OTA_PASS=<MQTT_PASS> ~/.platformio/penv/bin/pio run -e ota -t upload --upload-port <IP ESP>   # nạp qua Wi-Fi
```

`include/secrets.h` (không đưa lên git) giữ địa chỉ Pi và tài khoản MQTT; tạo từ `secrets.h.example`.
Nạp từ laptop không cần cài gì: mở https://espressif.github.io/esptool-js/ bằng Chrome/Edge, Connect, chọn file
`.pio/build/nodemcuv2/firmware.bin` ở địa chỉ `0x0`, Program.

## Wi-Fi

Wi-Fi ghi cố định trong `include/secrets.h` (`WIFI_SSID`, `WIFI_PASS`). Cấp nguồn là tự vào Wi-Fi, tự nối MQTT tới Pi,
tự nối lại khi mất sóng hoặc Pi khởi động lại. Không vào được Wi-Fi quá 20 s thì log nối tiếp in các mạng nhìn thấy.
Đổi Wi-Fi: sửa `secrets.h` rồi nạp lại (qua USB, hoặc OTA khi ESP còn ở mạng cũ).

Mạch đang chạy: `esp-b2e879` (MAC 30:83:98:b2:e8:79), gán Phòng ngủ, điều hòa "23" phát qua mạch này.

## Lệnh thử (chẩn đoán)

`{"req":"x","type":"test","mode":"mod"}` hoặc `"mode":"nomod"` trên `irhub/slave/<id>/cmd`: phát mã NEC 0x7E81AA55
có / không sóng mang, để dò module phát cần kiểu nào (mắt thu trên Pi đọc lại). Backend không gửi lệnh này.

## Đèn trên NodeMCU

| Đèn | Nghĩa |
|---|---|
| nháy nhanh | đang vào Wi-Fi |
| tắt | đã kết nối, sẵn sàng phát |
| nháy chậm 5 s | nút "Nhận biết" trên web |
