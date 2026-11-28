# Giao tiếp giữa bộ trung tâm và thiết bị

Tài liệu này là "hợp đồng" để firmware ESP8266 và module giọng nói khớp với backend. Backend đọc/ghi đúng các topic và trường dưới đây (xem `backend/irhub/transport.py`, `voice.py`, `ir_receiver.py`).

Mọi payload là JSON UTF-8. Tiền tố topic mặc định `irhub` (đổi bằng `MQTT_PREFIX`).

**Đăng nhập MQTT:** cấu hình mẫu `deploy/mosquitto-irhub.conf` bắt buộc tài khoản/mật khẩu. ESP8266 và module giọng nói phải kết nối bằng cùng tài khoản đặt ở `MQTT_USER`/`MQTT_PASS` của backend.

## 1. ESP8266 Slave (bộ phát IR ở các phòng)

Mỗi phòng có một hoặc nhiều bộ phát (phòng rộng hoặc có vật che). Firmware không cần biết mình ở phòng nào: việc gán phòng và chọn bộ phát cho từng thiết bị làm trên giao diện, lưu ở Pi.

`<id>` là mã riêng của từng mạch, nên dùng chip ID: `esp-` + 6 ký tự hex của `ESP.getChipId()`, ví dụ `esp-a1f3c2`. Chỉ dùng chữ, số, `-`, `_`, tối đa 32 ký tự.

| Hướng | Topic | QoS | Retain | Payload |
|---|---|---|---|---|
| ESP → Pi | `irhub/slave/<id>/status` | 1 | **có** | `{"online": true, "ip": "192.168.1.51", "rssi": -54, "fw": "1.0.2"}` |
| ESP → Pi (LWT) | `irhub/slave/<id>/status` | 1 | **có** | `{"online": false}` |
| Pi → ESP | `irhub/slave/<id>/cmd` | 1 | không | xem 1.2 |
| ESP → Pi | `irhub/slave/<id>/ack` | 1 | không | `{"req": "a1b2c3d4", "ok": true}` hoặc `{"req": "...", "ok": false, "err": "bad_payload"}` |
| Pi → ESP | `irhub/slave/<id>/identify` | 0 | không | `{"seconds": 5}` → nháy LED trên mạch để người dùng nhận ra |

### 1.1 Trạng thái và phát hiện bộ phát mới

- Khi kết nối MQTT: đặt **Last Will** = `{"online":false}` (retained) trên topic status, rồi publish status `online:true` (retained).
- **Gửi lại status mỗi 30 giây** (kèm `rssi` mới). Backend coi bộ phát mất kết nối nếu quá 90 giây (`SLAVE_STALE_S`) không nhận được status.
- Bộ phát chưa có trong CSDL sẽ được tự thêm với trạng thái "Chưa gán phòng". Người dùng gán phòng trong giao diện: **Cài đặt › Bộ phát IR**. Firmware không cần biết mình ở phòng nào.

### 1.2 Lệnh phát IR (`cmd`)

Hai dạng, tương ứng hai kiểu lưu trong bảng `commands`:

```json
{"req": "a1b2c3d4", "type": "protocol", "protocol": "NEC", "value": "0x20DF10EF", "bits": 32}
```

```json
{"req": "a1b2c3d4", "type": "raw", "freq": 38, "data": [9000, 4500, 560, 1690, 560, 560, "...", 560]}
```

- `protocol`: backend nhận dạng `NEC`, `SAMSUNG` (32 bit), `SONY` (12/15/20 bit) và `PANASONIC` (48 bit). Phát bằng IRremoteESP8266:

  | protocol | Lệnh phát | Ghi chú |
  |---|---|---|
  | `NEC` | `irsend.sendNEC(value, bits)` | |
  | `SAMSUNG` | `irsend.sendSAMSUNG(value, bits)` | |
  | `SONY` | `irsend.sendSony(value, bits, 2)` | thiết bị Sony cần nhận mã ít nhất 3 lần (1 + 2 lặp) |
  | `PANASONIC` | `irsend.sendPanasonic64(value, bits)` | `value` dài 48 bit, đọc bằng `strtoull` vào `uint64_t` |

  Giao thức không biết → gửi `ack` với `"ok": false, "err": "bad_payload"`.
- `value` là chuỗi hex, bit truyền đi đầu tiên là bit cao nhất, đúng quy ước của IRremoteESP8266. Đọc bằng `strtoull(value, nullptr, 16)`.
- `raw`: mảng thời gian (µs) xen kẽ mark/space, bắt đầu bằng mark. Phát bằng `irsend.sendRaw(buf, len, freq)`. Điều hòa thường thuộc dạng này, có thể dài 200–600 phần tử.
- Sau khi phát xong, **luôn gửi `ack` với đúng `req`**. Backend chờ ACK tối đa 3 giây (`ACK_TIMEOUT_S`). Không có ACK thì giao diện báo "Bộ phát không xác nhận".
- Mỗi bộ phát chỉ nhận một lệnh tại một thời điểm (backend tự xếp hàng).

**Lưu ý firmware:**
- PubSubClient mặc định chỉ nhận gói 256 byte. Lệnh RAW dài hơn nhiều, nên phải gọi `client.setBufferSize(8192)`.
- ArduinoJson: dùng `JsonDocument` đủ lớn (khoảng 12 KB cho 600 phần tử) và parse trực tiếp từ payload.

### 1.3 Khung firmware tham khảo

Firmware hoàn chỉnh (đã build, có cài Wi-Fi bằng điện thoại và nạp qua Wi-Fi): `firmware/esp8266-irhub/` (xem README trong đó). Khung dưới đây chỉ để đọc nhanh giao kèo.

Chỉ cần sửa các hằng số ở đầu file: Wi-Fi, IP của Raspberry Pi, tài khoản MQTT. Mở Serial Monitor ở 115200 baud để xem mạch đang làm gì.

```cpp
// platformio.ini: lib_deps = crankyoldgit/IRremoteESP8266, knolleary/PubSubClient, bblanchon/ArduinoJson@^7
#include <ESP8266WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <IRremoteESP8266.h>
#include <IRsend.h>

const char* WIFI_SSID = "TEN_WIFI";
const char* WIFI_PASS = "MAT_KHAU";
const char* MQTT_HOST = "192.168.1.10";  // IP của Raspberry Pi
const char* MQTT_USER = "irhub";         // trùng MQTT_USER / MQTT_PASS trong backend/.env
const char* MQTT_PASS = "MAT_KHAU_MQTT";

const uint16_t IR_LED = 4;              // GPIO4 (D2) → transistor/MOSFET → LED IR 940 nm
IRsend irsend(IR_LED);
WiFiClient net; PubSubClient mqtt(net);
String id, tStatus, tCmd, tAck, tIdentify;
uint16_t rawBuf[1024];

void publishStatus(bool online) {
  JsonDocument d; d["online"] = online;
  if (online) { d["ip"] = WiFi.localIP().toString(); d["rssi"] = WiFi.RSSI(); d["fw"] = "1.0.0"; }
  char out[160]; size_t n = serializeJson(d, out);
  mqtt.publish(tStatus.c_str(), (uint8_t*)out, n, true);   // retained
}

void onMessage(char* topic, byte* payload, unsigned int len) {
  JsonDocument d;
  if (deserializeJson(d, payload, len)) return;
  if (tIdentify == topic) {                 // nháy đèn trên mạch ~2,5 giây (đèn sáng ở mức thấp)
    Serial.println("Nhay den nhan biet");
    for (int i = 0; i < 10; i++) { digitalWrite(LED_BUILTIN, i % 2); delay(250); }
    digitalWrite(LED_BUILTIN, HIGH);
    return;
  }
  Serial.printf("Nhan lenh: %.*s\n", (int)len, (const char*)payload);
  bool ok = true;
  const char* type = d["type"] | "";
  if (!strcmp(type, "protocol")) {
    uint64_t v = strtoull(d["value"] | "0", nullptr, 16);
    uint16_t bits = d["bits"] | 32;
    const char* p = d["protocol"] | "";
    if (!strcmp(p, "NEC")) irsend.sendNEC(v, bits);
    else if (!strcmp(p, "SAMSUNG")) irsend.sendSAMSUNG(v, bits);
    else if (!strcmp(p, "SONY")) irsend.sendSony(v, bits, 2);
    else if (!strcmp(p, "PANASONIC")) irsend.sendPanasonic64(v, bits);
    else ok = false;
  } else if (!strcmp(type, "raw")) {
    JsonArray a = d["data"].as<JsonArray>();
    uint16_t n = 0;
    for (JsonVariant x : a) { if (n < 1024) rawBuf[n++] = x.as<uint16_t>(); }
    irsend.sendRaw(rawBuf, n, d["freq"] | 38);
  } else ok = false;

  JsonDocument ack; ack["req"] = d["req"]; ack["ok"] = ok; if (!ok) ack["err"] = "bad_payload";
  char out[96]; size_t m = serializeJson(ack, out);
  mqtt.publish(tAck.c_str(), (uint8_t*)out, m, false);
  Serial.println(ok ? "Da phat, gui ACK" : "Lenh khong hop le");
}

void connectMqtt() {
  while (!mqtt.connected()) {
    if (mqtt.connect(id.c_str(), MQTT_USER, MQTT_PASS, tStatus.c_str(), 1, true, "{\"online\":false}")) {
      mqtt.subscribe(tCmd.c_str(), 1);
      mqtt.subscribe(tIdentify.c_str(), 0);
      publishStatus(true);
      Serial.println("Da ket noi MQTT, ma bo phat: " + id);
    } else { Serial.printf("MQTT loi %d, thu lai sau 2 giay\n", mqtt.state()); delay(2000); }
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(LED_BUILTIN, OUTPUT); digitalWrite(LED_BUILTIN, HIGH);
  irsend.begin();
  char buf[16]; snprintf(buf, sizeof buf, "esp-%06x", ESP.getChipId()); id = buf;
  tStatus = "irhub/slave/" + id + "/status"; tCmd = "irhub/slave/" + id + "/cmd";
  tAck = "irhub/slave/" + id + "/ack";       tIdentify = "irhub/slave/" + id + "/identify";
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  while (WiFi.status() != WL_CONNECTED) delay(300);
  Serial.println("Wi-Fi OK, IP: " + WiFi.localIP().toString());
  mqtt.setServer(MQTT_HOST, 1883);
  mqtt.setBufferSize(8192);
  mqtt.setCallback(onMessage);
}

unsigned long lastStatus = 0;
void loop() {
  if (!mqtt.connected()) connectMqtt();
  mqtt.loop();
  if (millis() - lastStatus > 30000) { lastStatus = millis(); publishStatus(true); }
}
```

## 2. Module giọng nói

Module (dịch vụ `irhub-voice` trên Pi, nhận tiếng từ micro ESP32-S3 ở mục 2b) tự nhận dạng câu nói rồi **gửi chữ** lên bộ trung tâm. Pi tự tìm phòng, thiết bị, nút rồi phát lệnh (`backend/irhub/voice.py`).

| Hướng | Topic | Retain | Payload |
|---|---|---|---|
| Module → Pi | `irhub/voice/status` | **có** (LWT `{"online":false}`) | `{"online": true}` |
| Module → Pi | `irhub/voice/listening` | không | `{}` khi người dùng bắt đầu giữ nút nói (giao diện hiện "Đang nghe…") |
| Module → Pi | `irhub/voice/result` | không | `{"text": "bật tivi phòng khách"}` |
| Pi → Module | `irhub/voice/config` | **có** | `{"enabled": true, "sensitivity": "low" \| "mid" \| "high"}` |
| Module → Pi | `irhub/voice/result` (không có câu) | không | `{"text": "", "error": "no_speech" \| "error"}` |

Module mặc định là dịch vụ `irhub-voice` trên chính Pi ([giong-noi.md](giong-noi.md)). Chỉ chạy một module tại một thời điểm.
Pi bỏ qua `result` và `listening` có cờ retained.

- Nếu module chỉ nhận được một tập lệnh cố định (mã số), hãy đổi mã đó thành câu chữ tương ứng trước khi gửi `result`.
- Cùng bộ hiểu câu với ô "Gõ lệnh" của giao diện (`POST /api/voice/text`).
- Cách Pi hiểu câu: tên phòng + tên thiết bị (hoặc loại: "điều hòa", "tivi", "máy chiếu"; thiết bị IR khác theo chữ đầu của tên: "quạt") + thao tác: "bật/mở", "tắt", "24 độ", "tăng/giảm nhiệt độ", "chế độ sưởi/làm mát/hút ẩm/quạt", "gió mạnh/vừa/nhẹ/tự động", "tăng/giảm âm lượng", "âm lượng 20", "kênh 5", "kênh tiếp", "tắt tiếng/bật tiếng", "nguồn vào HDMI 1", "dừng hình", "tắt hình". Nút tự học được gọi theo tên ("mở Netflix", "đảo gió").
- Phát bằng mã **đã học và lưu** (bảng `commands`), cùng đường với nút trên web (`hub.do_action`). Điều hòa Panasonic: mã đã học là mẫu, Pi đổi nguồn / nhiệt độ / chế độ / gió theo trạng thái rồi phát lặp `AC_REPEAT` lần. Thiết bị khác: phát đúng mã từng nút, có thể nhiều lần ("22 độ" khi đang 25°C = 3 lần Nhiệt độ −).
- Bộ trung tâm giữ trạng thái ước tính của từng thiết bị (`device_state`). IR không báo ngược: "đã phát" không có nghĩa là thiết bị đã nhận.
- Sự kiện lên giao diện: `listening` → `processing` (kèm chữ nghe được) → `result` (hiểu / không hiểu + lý do), cùng `device_state` và `history`.
- Chữ có dấu hay không dấu đều được ("bat tivi phong khach"); so khớp theo nguyên từ.
- Tên thiết bị chứa tên loại khác (vd "Quạt điều hòa" chứa "điều hòa") vẫn được nhận đúng: cụm khớp dài hơn được ưu tiên.
- Thiếu tên phòng mà nhà có nhiều thiết bị cùng loại: dùng "phòng mặc định" trong **Cài đặt › Giọng nói**; không có thì báo lại câu cần nói rõ hơn.
- IR thường chỉ có một nút nguồn bật/tắt luân phiên; "bật"/"tắt" gửi `power_on`/`power_off` nếu đã học, không thì nút Nguồn.

## 2b. Micro di động ESP32-S3 (WebSocket)

Firmware "Edge Node" trên ESP32-S3 + INMP441 (giảm ồn WebRTC NSx trên ESP) nối tới `ws://<IP Pi>:8765/`
(máy chủ trong `backend/voice_service.py`, khóa `VOICE_WS_*`). Nhấn giữ nút GPIO7 trên ESP: ESP gửi liên tục gói nhị phân
PCM 16 kHz, 16-bit, mono (chữ `START` khi nhấn, `STOP` khi thả; thiếu `STOP` thì ngừng gói 1 giây là xong câu).
Pi nhận dạng rồi gửi `irhub/voice/result`. Có ESP nối là dịch vụ báo `irhub/voice/status {"online": true}`.
Micro duy nhất là ESP32-S3: Pi không gắn micro, web không có nút bắt đầu nghe.

## 3. Mắt thu và bộ phát IR gắn trên Raspberry Pi

### 3.1 Đấu dây và driver

Sơ đồ của máy này (cập nhật 28/11/2026): Pi gắn 1 mắt thu và 1 mắt phát, cả hai lấy nguồn từ chính Pi.

| Linh kiện | Chân linh kiện | Nối vào |
|---|---|---|
| Mắt thu VS1838B | VCC | Pi pin 1 (3,3 V, **không** 5 V: chân OUT sẽ đưa 5 V vào GPIO) |
| | GND | Pi pin 9 |
| | OUT | Pi GPIO17, pin 11 |
| Mắt phát (module IR_Rec_Send 360°) | VCC | Pi pin 2 (5 V) |
| | GND | Pi pin 6 |
| | SND | Pi GPIO18, pin 12 |

Micro **không** nối vào Pi: INMP441 gắn trên ESP32-S3 (micro di động), gửi tiếng qua Wi-Fi. ESP32-S3 và ESP8266
(1 mắt phát ở chân D2) dùng chung 1 nguồn cấp riêng.

```
dtoverlay=gpio-ir,gpio_pin=17
dtoverlay=gpio-ir-tx,gpio_pin=18
```

Nhân Linux tạo hai thiết bị `/dev/lirc0`, `/dev/lirc1`. Backend hỏi từng thiết bị xem nó thu hay phát (`ioctl LIRC_GET_FEATURES`) nên không cần biết số nào là số nào; muốn chỉ định thì đặt `IR_RX_DEVICE`, `IR_TX_DEVICE`.

### 3.2 Thu một lần bấm

- Đọc `/dev/lirc*` ở chế độ MODE2: mỗi sự kiện 4 byte, 8 bit cao là loại (xung/khoảng lặng/hết giờ), 24 bit thấp là thời gian µs.
- Gom tới khi im **50 ms** (`IR_END_GAP_MS`) thì coi là hết một lần bấm. 50 ms đủ dài để giữ trọn mã điều hòa gửi 2 khung cách nhau ~30 ms, và đủ ngắn để tách các lần bấm.
- Chuẩn hóa (`ir_frames.normalize`): tách khung ở khoảng lặng ≥ 7 ms; bỏ mã lặp NEC khi giữ nút (khung < 12 giá trị); các khung giống hệt (Sony gửi 3 lần) giữ 1; các khung khác nhau (điều hòa) giữ cả cụm kèm khoảng lặng giữa chúng.
- Mỗi lần học thu 3 lần bấm, so sánh từng xung (lệch tối đa 25% hoặc 150 µs). Khớp từ 90% trở lên (`LEARN_MIN_MATCH`) thì lấy trung bình. Nhận dạng được NEC/SAMSUNG/SONY/PANASONIC (đúng số bit, không dư xung) thì lưu giao thức, không thì lưu RAW.
- Tín hiệu đến sau khi phiên học hết giờ (15 giây) không được tính.
- Mắt thu đã lọc sóng mang nên không đo được tần số. Mã RAW được gán 38 kHz, đúng với đa số remote.

### 3.3 Hộp chờ và mã chuẩn

Thu tín hiệu chưa biết là nút gì (`ir hoc`, `POST /api/captures/listen`) thì kết quả vào bảng `captures` (**Hộp chờ**, thay cho thư mục `temp/`, `temp2/`): `kind = protocol` là phân tích được, `kind = raw` là chưa phân tích được. Sau đó gán thành nút của một thiết bị (`ir gan`, giao diện, `POST /api/captures/{id}/assign`).

Mỗi tín hiệu và mỗi nút có **mã chuẩn** `code_key` để nhận ra hai lần thu là cùng một mã dù tên khác nhau:

| Loại | Mã chuẩn | Ví dụ |
|---|---|---|
| Phân tích được | `<giao thức><số bit nếu là SONY>/<địa chỉ>/<lệnh>` (thập phân) | `NEC/4/2` (LG tăng âm lượng), `SONY12/1/18` |
| RAW | `RAW/<vân tay FNV-1a, 8 hex>/<số giá trị>`. Vân tay chỉ xét mỗi xung dài hơn, ngắn hơn hay bằng xung cách nó 2 vị trí (giống `decodeHash` của IRremoteESP8266), nên lệch vài chục µs giữa các lần thu không đổi mã | `RAW/9F2C41AA/211` |

Thu một mã đã có (trùng `code_key`; RAW còn so từng xung, lệch ≤ 25%) thì vẫn lưu, nhưng báo trùng với nút / tín hiệu nào. Người dùng chọn **dùng lại nút cũ** (`ir dunglai`, nút "Dùng lại" trên Hộp chờ, `POST /api/captures/{id}/link`) hoặc gán thành nút mới. Học thẳng vào nút (`ir hoc --gan`, trang Học mã) cũng báo trùng trước khi lưu.

Thư viện mã `irhub/ir_library.py` gợi ý hãng và nút cho mã giao thức đã biết: TV LG (NEC địa chỉ 4), Samsung (SAMSUNG địa chỉ 7), Sony (SONY12 địa chỉ 1) với các nút nguồn, âm lượng, kênh, tắt tiếng, nguồn vào. Hộp thoại gán tự chọn sẵn thiết bị và nút theo gợi ý. Điều hòa gửi cả trạng thái trong một khung dài nên không tra bảng được: học từng trạng thái cần dùng.

### 3.4 Bộ phát tại Pi (`pi-local`)

- Khi chạy thật (`PI_LOCAL_TX=1`, mặc định khi `IRHUB_SIMULATE=0`) backend tự thêm một bộ phát ảo mã `pi-local`, loại `pi_local`, tên "Bộ phát tại Pi (module 360°)". Gán nó cho phòng hoặc thiết bị như một ESP8266. Không xóa được, không có "nháy LED", trạng thái online = thiết bị phát `/dev/lirc*` mở được.
- Phát: mã giao thức được dựng lại thành xung (SONY 40 kHz và gửi 3 lần cách nhau đủ 45 ms, PANASONIC 37 kHz, còn lại 38 kHz); RAW phát nguyên. Đặt duty 33% và tần số sóng mang, rồi ghi mảng `uint32` vào `/dev/lirc*`. Driver yêu cầu số giá trị lẻ, ≤ 1024 giá trị và < 500 ms mỗi lần ghi, nên mã dài được chia ở khoảng lặng giữa các khung.
- `POST /api/send` với `slave_id` ép phát qua một bộ phát cụ thể (`pi-local` hoặc mã ESP). Mã RAW dài hơn `ESP_MAX_RAW` (1024) không gửi cho ESP8266 (lỗi `too_long`) nhưng phát được qua `pi-local`.
