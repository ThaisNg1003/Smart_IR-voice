// Bộ phát IR ESP8266 cho irhub: CHỈ PHÁT. Luồng lệnh: giao diện web → Pi 4 (irhub) → MQTT → ESP8266 → LED IR.
// Giao kèo MQTT: docs/giao-tiep-thiet-bi.md mục 1.
//   irhub/slave/<id>/status   ESP → Pi, retained, mỗi 30 s; LWT {"online":false}
//   irhub/slave/<id>/cmd      Pi → ESP: {"req","type":"protocol","protocol","value","bits"} | {"req","type":"raw","freq","data":[…]}
//   irhub/slave/<id>/ack      ESP → Pi: {"req","ok":true} | {"req","ok":false,"err"}
//   irhub/slave/<id>/identify Pi → ESP: {"seconds":5} → nháy đèn trên NodeMCU
// Wi-Fi và MQTT trong include/secrets.h. Cấp nguồn là tự vào Wi-Fi, tự nối MQTT, tự nối lại khi mất kết nối.
// Nạp lại qua Wi-Fi (OTA): IRHUB_OTA_PASS=<MQTT_PASS> pio run -e ota -t upload --upload-port <IP của ESP>
#include <Arduino.h>
#include <ESP8266WiFi.h>
#include <ArduinoOTA.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <IRremoteESP8266.h>
#include <IRsend.h>

#include "config.h"
#if __has_include("secrets.h")
#include "secrets.h"
#else
#error "Chưa có include/secrets.h: chép từ secrets.h.example rồi điền Wi-Fi, MQTT"
#endif

IRsend irsend(IR_PIN, IR_INVERTED, IR_MODULATION);
WiFiClient net;
PubSubClient mqtt(net);

String id, tStatus, tCmd, tAck, tIdentify;
static uint16_t rawBuf[MAX_RAW];
unsigned long lastStatus = 0, lastTry = 0, blinkUntil = 0, lastBlink = 0, wifiLostAt = 0, lastScan = 0;
bool wifiUp = false, otaStarted = false;

void publishStatus() {
  JsonDocument d;
  d["online"] = true;
  d["ip"] = WiFi.localIP().toString();
  d["rssi"] = WiFi.RSSI();
  d["fw"] = FW_VERSION;
  char out[160];
  size_t n = serializeJson(d, out, sizeof(out));
  mqtt.publish(tStatus.c_str(), (const uint8_t*)out, n, true);   // retained
  lastStatus = millis();
}

void sendAck(const char* req, bool ok, const char* err) {
  JsonDocument d;
  d["req"] = req;
  d["ok"] = ok;
  if (!ok) d["err"] = err;
  char out[128];
  size_t n = serializeJson(d, out, sizeof(out));
  mqtt.publish(tAck.c_str(), (const uint8_t*)out, n, false);
}

// Trả nullptr nếu phát được, ngược lại mã lỗi gửi kèm ACK.
const char* sendProtocol(JsonDocument& d) {
  const char* p = d["protocol"] | "";
  const char* vs = d["value"] | "";
  uint16_t bits = d["bits"] | 0;
  if (!*vs) return "bad_payload";
  uint64_t v = strtoull(vs, nullptr, 16);
  if (!strcmp(p, "NEC")) irsend.sendNEC(v, bits ? bits : 32);
  else if (!strcmp(p, "SAMSUNG")) irsend.sendSAMSUNG(v, bits ? bits : 32);
  else if (!strcmp(p, "SONY")) irsend.sendSony(v, bits ? bits : 12, 2);        // Sony cần nhận ít nhất 3 lần
  else if (!strcmp(p, "PANASONIC")) irsend.sendPanasonic64(v, bits ? bits : 48);
  else return "bad_payload";
  return nullptr;
}

const char* sendRawCmd(JsonDocument& d) {
  JsonArray a = d["data"].as<JsonArray>();
  if (a.isNull() || a.size() == 0) return "bad_payload";
  if (a.size() > MAX_RAW) return "too_long";
  uint16_t n = 0;
  for (JsonVariant x : a) {
    uint32_t us = x.as<uint32_t>();
    if (us == 0 || us > 65535) return "bad_payload";
    rawBuf[n++] = us;
  }
  uint16_t khz = d["freq"] | 38;
  irsend.sendRaw(rawBuf, n, khz);
  return nullptr;
}

void onMessage(char* topic, byte* payload, unsigned int len) {
  JsonDocument d;
  // const char* → ArduinoJson chép chuỗi ra; bộ đệm payload sẽ bị ghi đè khi publish ACK
  if (deserializeJson(d, (const char*)payload, len)) {
    Serial.println("[cmd] JSON loi");
    return;
  }
  if (tIdentify == topic) {
    unsigned long s = d["seconds"] | 5;
    blinkUntil = millis() + s * 1000UL;
    Serial.printf("[nhan biet] nhay den %lu s\n", s);
    return;
  }
  char req[40];
  strlcpy(req, d["req"] | "", sizeof(req));
  const char* type = d["type"] | "";
  unsigned long t0 = millis();
  const char* err;
  if (!strcmp(type, "test")) {
    // Chẩn đoán module phát (backend không gửi lệnh này). mode: mod | nomod | inv | invnomod → mã NEC 0x7E81AA55
    // (có/không sóng mang, thường/đảo mức); on | on_inv → giữ chân D2 ở mức kích 3 s để soi camera điện thoại.
    const char* m = d["mode"] | "mod";
    if (!strncmp(m, "on", 2)) {
      digitalWrite(IR_PIN, strcmp(m, "on_inv") ? HIGH : LOW);
      delay(3000);
    } else {
      IRsend tx(IR_PIN, !strncmp(m, "inv", 3), strstr(m, "nomod") == nullptr);
      tx.begin();
      tx.sendNEC(tx.encodeNEC(0x7E, 0x55), 32);
    }
    irsend.begin();                                 // trả chân D2 về mức nghỉ của cấu hình chính
    err = nullptr;
  } else {
    err = !strcmp(type, "protocol") ? sendProtocol(d) : !strcmp(type, "raw") ? sendRawCmd(d) : "bad_payload";
  }
  Serial.printf("[cmd] %s %s -> %s (%lu ms)\n", req, type, err ? err : "da phat", millis() - t0);
  sendAck(req, err == nullptr, err);
}

void connectMqtt() {
  Serial.printf("[mqtt] ket noi %s:%d ...\n", MQTT_HOST, MQTT_PORT);
  if (mqtt.connect(id.c_str(), MQTT_USER, MQTT_PASS, tStatus.c_str(), 1, true, "{\"online\":false}")) {
    mqtt.subscribe(tCmd.c_str(), 1);
    mqtt.subscribe(tIdentify.c_str(), 0);
    publishStatus();
    Serial.printf("[mqtt] da ket noi, id %s\n", id.c_str());
  } else {
    Serial.printf("[mqtt] loi %d (4/5 = sai tai khoan, -2 = khong toi duoc Pi)\n", mqtt.state());
  }
}

// Không vào được Wi-Fi: in các mạng 2,4 GHz nhìn thấy để biết sai tên hay sai mật khẩu.
void scanReport() {
  int n = WiFi.scanNetworks();
  Serial.printf("[wifi] khong vao duoc \"%s\" (trang thai %d). Thay %d mang:\n", WIFI_SSID, WiFi.status(), n);
  for (int i = 0; i < n && i < 15; i++)
    Serial.printf("[wifi]   \"%s\" RSSI %d kenh %d%s\n", WiFi.SSID(i).c_str(), WiFi.RSSI(i), WiFi.channel(i),
                  WiFi.SSID(i) == WIFI_SSID ? "  <- dung ten" : "");
  WiFi.scanDelete();
}

void setup() {
  Serial.begin(115200);
  delay(100);
  pinMode(LED_BUILTIN, OUTPUT);
  digitalWrite(LED_BUILTIN, HIGH);                  // đèn trên NodeMCU sáng ở mức thấp
  irsend.begin();

  char buf[16];
  snprintf(buf, sizeof(buf), "esp-%06x", ESP.getChipId());
  id = buf;
  String base = "irhub/slave/" + id;
  tStatus = base + "/status";
  tCmd = base + "/cmd";
  tAck = base + "/ack";
  tIdentify = base + "/identify";
  Serial.printf("\n[irhub] bo phat %s, fw %s, IR o GPIO%d (song mang %s)\n", id.c_str(), FW_VERSION, IR_PIN,
                IR_MODULATION ? "38 kHz do ESP tao" : "do module tao");

  WiFi.persistent(false);                           // Wi-Fi lấy từ firmware, không ghi flash mỗi lần khởi động
  WiFi.mode(WIFI_STA);
  WiFi.hostname(id);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  wifiLostAt = millis();
  Serial.printf("[wifi] ket noi \"%s\" ...\n", WIFI_SSID);

  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setBufferSize(8192);                         // lệnh RAW dài (mặc định chỉ 256 byte)
  mqtt.setKeepAlive(30);
  mqtt.setCallback(onMessage);
}

void loop() {
  unsigned long now = millis();
  if (WiFi.status() != WL_CONNECTED) {
    if (wifiUp) { wifiUp = false; wifiLostAt = now; Serial.println("[wifi] mat ket noi, dang thu lai"); }
    if (now - lastBlink > 150) { lastBlink = now; digitalWrite(LED_BUILTIN, !digitalRead(LED_BUILTIN)); }   // nháy nhanh
    if (now - wifiLostAt > 20000 && now - lastScan > 60000) {   // quá 20 s: báo các mạng nhìn thấy, mỗi phút một lần
      lastScan = now;
      scanReport();
      WiFi.begin(WIFI_SSID, WIFI_PASS);
    }
    delay(10);
    return;
  }
  if (!wifiUp) {
    wifiUp = true;
    digitalWrite(LED_BUILTIN, HIGH);
    Serial.printf("[wifi] da ket noi, IP %s, RSSI %d dBm\n", WiFi.localIP().toString().c_str(), WiFi.RSSI());
    if (!otaStarted) {
      ArduinoOTA.setHostname(id.c_str());
      ArduinoOTA.setPassword(MQTT_PASS);
      ArduinoOTA.onStart([]() { Serial.println("[ota] dang nap firmware moi qua Wi-Fi"); });
      ArduinoOTA.begin();
      otaStarted = true;
    }
    lastTry = 0;
  }
  ArduinoOTA.handle();
  if (!mqtt.connected()) {
    if (lastTry == 0 || now - lastTry > RECONNECT_EVERY_MS) { lastTry = now; connectMqtt(); }
  } else {
    mqtt.loop();
    if (now - lastStatus > STATUS_EVERY_MS) publishStatus();
  }
  if (blinkUntil && (long)(blinkUntil - now) > 0) {
    if (now - lastBlink > 250) { lastBlink = now; digitalWrite(LED_BUILTIN, !digitalRead(LED_BUILTIN)); }
  } else if (blinkUntil) {
    blinkUntil = 0;
    digitalWrite(LED_BUILTIN, HIGH);
  }
  delay(2);
}
