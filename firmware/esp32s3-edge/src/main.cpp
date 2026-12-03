// =============================================================================
//  Edge Node — ESP32-S3 + INMP441 + Push-to-Talk
//  Thu âm 16 kHz/16-bit/mono, khử nhiễu WebRTC NSx, stream qua WebSocket tới
//  Raspberry Pi (Central Hub).
//
//  Task 1 "audio" (core 1, ưu tiên cao): nút + I2S + khử nhiễu -> hàng đợi
//  Task 2 "net"   (core 0)             : hàng đợi -> WebSocket (START/BIN/STOP)
// =============================================================================
#include <Arduino.h>

#include "app.h"

QueueHandle_t g_audioQueue = nullptr;
AppStats g_stats;

static void haltWithError(const char* msg) {
    Serial.printf("[main] LOI NGHIEM TRONG: %s — khoi dong lai sau 5 s\n", msg);
    delay(5000);
    ESP.restart();
}

void setup() {
    Serial.begin(115200);
    delay(300);
    Serial.println();
    Serial.println("=== Edge Node: ESP32-S3 + INMP441 + WebRTC NSx + WebSocket ===");

    g_audioQueue = xQueueCreate(AUDIO_QUEUE_LEN, sizeof(AudioMsg));
    if (g_audioQueue == nullptr) haltWithError("khong tao duoc hang doi");

    if (!netTaskStart()) haltWithError("khong tao duoc task mang");
    if (!audioTaskStart()) haltWithError("khong khoi tao duoc task audio");

    Serial.printf("[main] San sang. Nhan giu nut GPIO%d de noi. Heap trong: %u bytes\n",
                  PTT_BUTTON_PIN, (unsigned)ESP.getFreeHeap());
}

void loop() {
#if STATS_INTERVAL_MS > 0
    static uint32_t last = 0;
    if (millis() - last >= STATS_INTERVAL_MS) {
        last = millis();
        Serial.printf(
            "[stats] ws=%s talk=%d | cap=%lu queued=%lu sent=%lu | drop_q=%lu drop_net=%lu | "
            "i2s_err=%lu clip=%lu | ns avg=%luus max=%luus | heap=%u\n",
            g_stats.wsConnected ? "ON" : "off", g_stats.talking ? 1 : 0,
            (unsigned long)g_stats.framesCaptured, (unsigned long)g_stats.framesQueued,
            (unsigned long)g_stats.framesSent, (unsigned long)g_stats.framesDroppedQueue,
            (unsigned long)g_stats.framesDroppedNet, (unsigned long)g_stats.i2sErrors,
            (unsigned long)g_stats.clipped, (unsigned long)g_stats.nsAvgUs,
            (unsigned long)g_stats.nsMaxUs, (unsigned)ESP.getFreeHeap());
    }
#endif
    vTaskDelay(pdMS_TO_TICKS(100));
}
