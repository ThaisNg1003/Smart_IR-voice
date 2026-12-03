// =============================================================================
//  audio_task.cpp — Task 1 (High Priority)
//    * Đọc nút Push-to-Talk (chống dội) mỗi khung 10 ms
//    * Đọc I2S đúng từng khung 160 mẫu (320 bytes) — nhịp do clock I2S quyết định
//    * Khử nhiễu bằng WebRtcNsx_Process
//    * Đẩy START / khung âm thanh / STOP vào hàng đợi cho Task 2
// =============================================================================
#include <Arduino.h>

#include "app.h"
#include "esp_timer.h"
#include "i2s_mic.h"
#include "noise_suppressor.h"

static I2sMic s_mic;
static NoiseSuppressor s_ns;
static AudioMsg s_msg;  // bộ đệm tĩnh, tránh tốn stack

// ----------------------------- Nút nhấn (chống dội) --------------------------
class DebouncedButton {
public:
    void begin(int pin, uint8_t stableFrames) {
        pin_ = pin;
        need_ = stableFrames;
        pinMode(pin_, INPUT_PULLUP);
    }
    // Gọi mỗi 10 ms. Trả về trạng thái đã ổn định (true = đang nhấn).
    bool update() {
        bool raw = digitalRead(pin_) == LOW;  // INPUT_PULLUP: nhấn = LOW
        if (raw == state_) {
            count_ = 0;
        } else if (++count_ >= need_) {
            state_ = raw;
            count_ = 0;
        }
        return state_;
    }

private:
    int pin_ = -1;
    uint8_t need_ = 3;
    uint8_t count_ = 0;
    bool state_ = false;
};

static DebouncedButton s_button;

// ----------------------------- Hàng đợi --------------------------------------
static bool queueControl(MsgType t) {
    s_msg.type = t;
    // Lệnh điều khiển quan trọng hơn audio: chờ tối đa 5 ms (DMA còn 80 ms đệm).
    return xQueueSend(g_audioQueue, &s_msg, pdMS_TO_TICKS(5)) == pdTRUE;
}

static void queueAudio(const int16_t* pcm) {
    s_msg.type = MsgType::Audio;
    memcpy(s_msg.pcm, pcm, AUDIO_FRAME_BYTES);
    // Không bao giờ chặn task thu âm: hàng đợi đầy thì bỏ khung.
    if (xQueueSend(g_audioQueue, &s_msg, 0) == pdTRUE) {
        g_stats.framesQueued = g_stats.framesQueued + 1;
    } else {
        g_stats.framesDroppedQueue = g_stats.framesDroppedQueue + 1;
    }
}

// ----------------------------- Task ------------------------------------------
static void audioTask(void*) {
    static int16_t frame[AUDIO_FRAME_SAMPLES];
    bool streamOpen = false;  // đã gửi START, chưa gửi STOP
    uint32_t nsAvg = 0;

    for (;;) {
        // 1) Đọc đúng 1 khung 10 ms (chặn cho tới khi DMA có đủ 160 mẫu)
        if (!s_mic.readFrame(frame)) {
            g_stats.i2sErrors = g_stats.i2sErrors + 1;
            continue;
        }
        g_stats.framesCaptured = g_stats.framesCaptured + 1;

        // 2) Kiểm tra nút (mỗi khung = 10 ms)
        const bool pressed = s_button.update();

        // 3) Khử nhiễu (luôn chạy nếu NS_RUN_WHEN_IDLE để ước lượng nhiễu luôn sẵn sàng)
        if (NS_RUN_WHEN_IDLE || pressed || streamOpen) {
            const int64_t t0 = esp_timer_get_time();
            s_ns.process(frame, frame);  // in-place an toàn
            const uint32_t dt = (uint32_t)(esp_timer_get_time() - t0);
            nsAvg = (nsAvg * 15 + dt) / 16;
            g_stats.nsAvgUs = nsAvg;
            if (dt > g_stats.nsMaxUs) g_stats.nsMaxUs = dt;
        }

        // 4) Máy trạng thái START -> AUDIO... -> STOP (tự thử lại nếu hàng đợi đầy)
        if (pressed && !streamOpen) {
            if (queueControl(MsgType::Start)) {
                streamOpen = true;
                Serial.println("[audio] PTT nhan -> START");
            }
        }
        if (pressed && streamOpen) {
            queueAudio(frame);
        }
        if (!pressed && streamOpen) {
            if (queueControl(MsgType::Stop)) {
                streamOpen = false;
                Serial.println("[audio] PTT tha -> STOP");
            }
        }
        g_stats.talking = streamOpen;
        g_stats.clipped = g_stats.clipped + s_mic.takeClipCount();
    }
}

bool audioTaskStart() {
    s_button.begin(PTT_BUTTON_PIN, PTT_DEBOUNCE_FRAMES);

    if (!s_ns.begin(AUDIO_SAMPLE_RATE, NS_POLICY)) {
        Serial.println("[audio] LOI: khoi tao WebRTC NSx that bai");
        return false;
    }

    I2sMicConfig mc;
    mc.port = I2S_PORT_NUM;
    mc.pinSck = I2S_PIN_SCK;
    mc.pinWs = I2S_PIN_WS;
    mc.pinSd = I2S_PIN_SD;
    mc.sampleRate = AUDIO_SAMPLE_RATE;
    mc.frameSamples = AUDIO_FRAME_SAMPLES;
    mc.dmaBufCount = I2S_DMA_BUF_COUNT;
    mc.rightChannel = MIC_USE_RIGHT_CHANNEL;
    mc.gainBits = MIC_GAIN_BITS;
    mc.dcBlock = MIC_DC_BLOCK;
    if (!s_mic.begin(mc)) {
        Serial.println("[audio] LOI: khoi tao I2S/INMP441 that bai");
        return false;
    }

    BaseType_t ok = xTaskCreatePinnedToCore(audioTask, "audio", AUDIO_TASK_STACK, nullptr,
                                            AUDIO_TASK_PRIO, nullptr, AUDIO_TASK_CORE);
    return ok == pdPASS;
}
