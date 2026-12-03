// =============================================================================
//  net_task.cpp — Task 2 (Communication)
//    * Kết nối Wi-Fi, giữ kết nối WebSocket tới Raspberry Pi
//    * Lấy bản tin từ hàng đợi:
//        START  -> sendTXT("START")
//        AUDIO  -> sendBIN(PCM 16 kHz/16-bit/mono đã khử nhiễu)
//        STOP   -> sendTXT("STOP")
//  Mọi lệnh gọi WebSocketsClient đều nằm trong task này (thư viện không thread-safe).
// =============================================================================
#include <Arduino.h>
#include <WebSocketsClient.h>
#include <WiFi.h>

#include "app.h"

static WebSocketsClient s_ws;

// Trạng thái phiên: true nếu START đã gửi thành công và kết nối chưa rớt.
// Nếu rớt kết nối giữa chừng, phần âm thanh còn lại của lượt nói bị bỏ
// (server không nhận được START nên không ghép nhầm vào lượt khác).
static bool s_sessionActive = false;

static uint8_t s_batch[AUDIO_FRAME_BYTES * WS_FRAMES_PER_PACKET];
static size_t s_batchLen = 0;

static void onWsEvent(WStype_t type, uint8_t* payload, size_t length) {
    switch (type) {
        case WStype_CONNECTED:
            g_stats.wsConnected = true;
            Serial.printf("[net] WebSocket da ket noi ws://%s:%d%s\n", WS_HOST, WS_PORT, WS_PATH);
            break;
        case WStype_DISCONNECTED:
            if (g_stats.wsConnected) Serial.println("[net] WebSocket mat ket noi");
            g_stats.wsConnected = false;
            s_sessionActive = false;
            s_batchLen = 0;
            break;
        case WStype_TEXT:
            // Server (Pi) có thể gửi phản hồi, ví dụ kết quả STT — chỉ in ra log.
            Serial.printf("[net] Server: %.*s\n", (int)length, (const char*)payload);
            break;
        case WStype_ERROR:
            Serial.println("[net] WebSocket loi");
            break;
        default:
            break;
    }
}

static bool flushBatch() {
    if (s_batchLen == 0) return true;
    const size_t frames = s_batchLen / AUDIO_FRAME_BYTES;
    const bool ok = s_ws.sendBIN(s_batch, s_batchLen);
    if (ok) {
        g_stats.framesSent = g_stats.framesSent + frames;
    } else {
        g_stats.framesDroppedNet = g_stats.framesDroppedNet + frames;
    }
    s_batchLen = 0;
    return ok;
}

static void handleMessage(const AudioMsg& m) {
    switch (m.type) {
        case MsgType::Start:
            s_batchLen = 0;
            if (s_ws.isConnected() && s_ws.sendTXT("START")) {
                s_sessionActive = true;
            } else {
                s_sessionActive = false;
                Serial.println("[net] Chua ket noi server — bo qua luot noi nay");
            }
            break;

        case MsgType::Audio:
            if (!s_sessionActive) {
                g_stats.framesDroppedNet = g_stats.framesDroppedNet + 1;
                break;
            }
            memcpy(s_batch + s_batchLen, m.pcm, AUDIO_FRAME_BYTES);
            s_batchLen += AUDIO_FRAME_BYTES;
            if (s_batchLen >= sizeof(s_batch)) {
                if (!flushBatch()) s_sessionActive = false;
            }
            break;

        case MsgType::Stop:
            if (s_sessionActive) {
                flushBatch();  // gửi nốt phần còn lại trước STOP
                s_ws.sendTXT("STOP");
            }
            s_sessionActive = false;
            s_batchLen = 0;
            break;
    }
}

static void netTask(void*) {
    static AudioMsg msg;

    WiFi.persistent(false);
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);  // tắt modem-sleep: giảm độ trễ/jitter khi stream
    WiFi.setAutoReconnect(true);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    Serial.printf("[net] Dang ket noi Wi-Fi \"%s\"...\n", WIFI_SSID);

    s_ws.begin(WS_HOST, WS_PORT, WS_PATH);
    s_ws.onEvent(onWsEvent);
    s_ws.setReconnectInterval(WS_RECONNECT_MS);
    s_ws.enableHeartbeat(WS_HEARTBEAT_MS, 3000, 2);

    bool wifiWasUp = false;
    for (;;) {
        const bool wifiUp = WiFi.status() == WL_CONNECTED;
        if (wifiUp != wifiWasUp) {
            if (wifiUp) {
                Serial.printf("[net] Wi-Fi OK, IP %s, RSSI %d dBm\n",
                              WiFi.localIP().toString().c_str(), WiFi.RSSI());
            } else {
                Serial.println("[net] Mat Wi-Fi, dang ket noi lai...");
            }
            wifiWasUp = wifiUp;
        }

        // Chờ bản tin tối đa 2 ms, sau đó xử lý hết những gì đang có trong hàng đợi
        if (xQueueReceive(g_audioQueue, &msg, pdMS_TO_TICKS(2)) == pdTRUE) {
            do {
                handleMessage(msg);
            } while (xQueueReceive(g_audioQueue, &msg, 0) == pdTRUE);
        }

        if (wifiUp) {
            s_ws.loop();
        } else {
            vTaskDelay(pdMS_TO_TICKS(10));
        }
    }
}

bool netTaskStart() {
    BaseType_t ok = xTaskCreatePinnedToCore(netTask, "net", NET_TASK_STACK, nullptr,
                                            NET_TASK_PRIO, nullptr, NET_TASK_CORE);
    return ok == pdPASS;
}
