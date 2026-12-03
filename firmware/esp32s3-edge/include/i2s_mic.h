// =============================================================================
//  i2s_mic.h — Đọc micro INMP441 qua I2S, trả về khung PCM int16 mono.
//  Hỗ trợ cả Arduino-ESP32 2.x (ESP-IDF 4.4, driver I2S cũ) và 3.x (ESP-IDF 5,
//  driver i2s_std mới).
// =============================================================================
#pragma once
#include <stddef.h>
#include <stdint.h>

struct I2sMicConfig {
    int port;            // 0 hoặc 1
    int pinSck;
    int pinWs;
    int pinSd;
    uint32_t sampleRate; // 16000
    size_t frameSamples; // 160 (10 ms)
    int dmaBufCount;     // số bộ đệm DMA, mỗi bộ = 1 khung
    bool rightChannel;   // INMP441 L/R = 3V3
    int gainBits;        // dịch trái thêm khi chuyển 24 -> 16 bit
    bool dcBlock;        // bật lọc chặn DC
};

class I2sMic {
public:
    bool begin(const I2sMicConfig& cfg);

    // Chặn (block) cho đến khi đủ 1 khung — nhịp 10 ms do xung clock I2S quyết định.
    // out: cfg.frameSamples mẫu int16. Trả về false nếu lỗi đọc.
    bool readFrame(int16_t* out);

    // Số mẫu bị clip (bão hòa) kể từ lần gọi trước — để chỉnh MIC_GAIN_BITS.
    uint32_t takeClipCount();

private:
    bool readRaw(void* dst, size_t bytes);
    I2sMicConfig cfg_{};
    int32_t* raw_ = nullptr;   // khung thô 32-bit từ DMA
    void* rxHandle_ = nullptr; // i2s_chan_handle_t (IDF5)
    // trạng thái lọc chặn DC (Q15)
    int32_t dcPrevIn_ = 0;
    int32_t dcPrevOut_ = 0;
    uint32_t clipCount_ = 0;
};
