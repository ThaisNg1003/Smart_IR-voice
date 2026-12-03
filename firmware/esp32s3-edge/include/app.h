// =============================================================================
//  app.h — Kiểu dữ liệu dùng chung giữa Task 1 (audio) và Task 2 (mạng)
// =============================================================================
#pragma once
#include <stdint.h>

#include "config.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"

enum class MsgType : uint8_t {
    Start = 1,  // người dùng bắt đầu nhấn nút  -> sendTXT("START")
    Audio = 2,  // 1 khung 10 ms đã khử nhiễu   -> sendBIN(320 bytes)
    Stop = 3,   // người dùng thả nút           -> sendTXT("STOP")
};

struct AudioMsg {
    MsgType type;
    int16_t pcm[AUDIO_FRAME_SAMPLES];  // chỉ dùng khi type == Audio
};

// Thống kê (chỉ đọc ngoài task để in log, không cần khóa).
struct AppStats {
    volatile uint32_t framesCaptured = 0;   // tổng khung đọc từ I2S
    volatile uint32_t framesQueued = 0;     // khung đưa vào hàng đợi
    volatile uint32_t framesDroppedQueue = 0;  // rơi do hàng đợi đầy
    volatile uint32_t framesSent = 0;       // khung đã sendBIN
    volatile uint32_t framesDroppedNet = 0; // rơi do mất kết nối
    volatile uint32_t i2sErrors = 0;
    volatile uint32_t clipped = 0;          // mẫu bị bão hòa
    volatile uint32_t nsMaxUs = 0;          // thời gian khử nhiễu lớn nhất / khung
    volatile uint32_t nsAvgUs = 0;          // trung bình trượt
    volatile bool wsConnected = false;
    volatile bool talking = false;
};

extern QueueHandle_t g_audioQueue;
extern AppStats g_stats;

// Task 1 — đọc nút + I2S + khử nhiễu (ưu tiên cao)
bool audioTaskStart();
// Task 2 — Wi-Fi + WebSocket client
bool netTaskStart();
