// Cấu hình phần cứng bộ phát. Wi-Fi và MQTT nằm trong secrets.h (không đưa lên git).
#pragma once

#define FW_VERSION "2.0.0"

// Chân tín hiệu của module phát: D2 = GPIO4 (không phải chân khởi động; tránh D3, D4, D8).
#define IR_PIN 4

// true  = ESP8266 tự tạo sóng mang 38 kHz (module chỉ có LED IR / transistor: module 360°, KY-005, chân DAT/S/SND).
// false = module TỰ tạo sóng 38 kHz trên bo (loại có chip 555, chân TXD): ESP8266 chỉ xuất bao xung.
#define IR_MODULATION true

// true nếu module bật LED khi chân tín hiệu ở mức THẤP.
#define IR_INVERTED false

// Mã RAW dài nhất nhận được (khớp ESP_MAX_RAW trong backend/.env). Mã điều hòa Panasonic: 439 giá trị.
#define MAX_RAW 1024

#define STATUS_EVERY_MS 30000UL      // backend coi là mất kết nối sau 90 s không có status
#define RECONNECT_EVERY_MS 5000UL
