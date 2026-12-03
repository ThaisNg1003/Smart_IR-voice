#include "i2s_mic.h"

#include <stdlib.h>
#include <string.h>

#include "esp_heap_caps.h"
#include "esp_idf_version.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"

#if ESP_IDF_VERSION_MAJOR >= 5
#include "driver/i2s_std.h"
#define I2S_MIC_NEW_DRIVER 1
#else
#include "driver/i2s.h"
#define I2S_MIC_NEW_DRIVER 0
#endif

static const char* TAG = "i2s_mic";
static const uint32_t kReadTimeoutMs = 100;

// Hệ số lọc chặn DC: y[n] = x[n] - x[n-1] + a*y[n-1], a = 0.992 (Q15) -> fc ~ 20 Hz @16 kHz
static const int32_t kDcAlphaQ15 = 32506;

bool I2sMic::begin(const I2sMicConfig& cfg) {
    cfg_ = cfg;
    raw_ = static_cast<int32_t*>(heap_caps_malloc(cfg.frameSamples * sizeof(int32_t),
                                                  MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT));
    if (raw_ == nullptr) {
        ESP_LOGE(TAG, "Khong cap phat duoc bo dem I2S");
        return false;
    }

#if I2S_MIC_NEW_DRIVER
    i2s_chan_config_t chanCfg = I2S_CHANNEL_DEFAULT_CONFIG((i2s_port_t)cfg.port, I2S_ROLE_MASTER);
    chanCfg.dma_desc_num = cfg.dmaBufCount;
    chanCfg.dma_frame_num = cfg.frameSamples;  // 1 bộ đệm DMA = 1 khung 10 ms
    i2s_chan_handle_t rx = nullptr;
    if (i2s_new_channel(&chanCfg, nullptr, &rx) != ESP_OK) {
        ESP_LOGE(TAG, "i2s_new_channel that bai");
        return false;
    }

    i2s_std_config_t stdCfg = {
        .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(cfg.sampleRate),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_MONO),
        .gpio_cfg = {
            .mclk = I2S_GPIO_UNUSED,
            .bclk = (gpio_num_t)cfg.pinSck,
            .ws = (gpio_num_t)cfg.pinWs,
            .dout = I2S_GPIO_UNUSED,
            .din = (gpio_num_t)cfg.pinSd,
            .invert_flags = {.mclk_inv = false, .bclk_inv = false, .ws_inv = false},
        },
    };
    // ESP32-S3: macro mặc định đặt slot_mask = BOTH kể cả khi MONO -> phải chọn rõ kênh.
    stdCfg.slot_cfg.slot_mask = cfg.rightChannel ? I2S_STD_SLOT_RIGHT : I2S_STD_SLOT_LEFT;

    if (i2s_channel_init_std_mode(rx, &stdCfg) != ESP_OK || i2s_channel_enable(rx) != ESP_OK) {
        ESP_LOGE(TAG, "Khoi tao I2S std mode that bai");
        i2s_del_channel(rx);
        return false;
    }
    rxHandle_ = rx;
#else
    i2s_config_t i2sCfg = {};
    i2sCfg.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_RX);
    i2sCfg.sample_rate = cfg.sampleRate;
    i2sCfg.bits_per_sample = I2S_BITS_PER_SAMPLE_32BIT;
    i2sCfg.channel_format = cfg.rightChannel ? I2S_CHANNEL_FMT_ONLY_RIGHT : I2S_CHANNEL_FMT_ONLY_LEFT;
    i2sCfg.communication_format = I2S_COMM_FORMAT_STAND_I2S;
    i2sCfg.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
    i2sCfg.dma_buf_count = cfg.dmaBufCount;
    i2sCfg.dma_buf_len = cfg.frameSamples;
    i2sCfg.use_apll = false;

    if (i2s_driver_install((i2s_port_t)cfg.port, &i2sCfg, 0, nullptr) != ESP_OK) {
        ESP_LOGE(TAG, "i2s_driver_install that bai");
        return false;
    }
    i2s_pin_config_t pins = {};
    pins.mck_io_num = I2S_PIN_NO_CHANGE;
    pins.bck_io_num = cfg.pinSck;
    pins.ws_io_num = cfg.pinWs;
    pins.data_out_num = I2S_PIN_NO_CHANGE;
    pins.data_in_num = cfg.pinSd;
    if (i2s_set_pin((i2s_port_t)cfg.port, &pins) != ESP_OK) {
        ESP_LOGE(TAG, "i2s_set_pin that bai");
        i2s_driver_uninstall((i2s_port_t)cfg.port);
        return false;
    }
#endif

    // Bỏ vài khung đầu: INMP441 cần ~ 85 ms sau khi có clock để ổn định.
    for (int i = 0; i < 10; ++i) readRaw(raw_, cfg_.frameSamples * sizeof(int32_t));
    return true;
}

bool I2sMic::readRaw(void* dst, size_t bytes) {
    uint8_t* p = static_cast<uint8_t*>(dst);
    size_t done = 0;
    while (done < bytes) {
        size_t n = 0;
#if I2S_MIC_NEW_DRIVER
        esp_err_t err = i2s_channel_read((i2s_chan_handle_t)rxHandle_, p + done, bytes - done, &n, kReadTimeoutMs);
#else
        esp_err_t err = i2s_read((i2s_port_t)cfg_.port, p + done, bytes - done, &n,
                                 pdMS_TO_TICKS(kReadTimeoutMs));
#endif
        if (err != ESP_OK || n == 0) return false;
        done += n;
    }
    return true;
}

bool I2sMic::readFrame(int16_t* out) {
    if (!readRaw(raw_, cfg_.frameSamples * sizeof(int32_t))) return false;

    // INMP441: 24-bit có dấu, căn trái trong từ 32-bit -> x24 = raw >> 8
    // int16 = x24 >> (8 - gainBits), bão hòa nếu vượt.
    const int shift = 8 - cfg_.gainBits;
    for (size_t i = 0; i < cfg_.frameSamples; ++i) {
        int32_t x = raw_[i] >> 8;
        if (cfg_.dcBlock) {
            int32_t y = x - dcPrevIn_ + (int32_t)(((int64_t)kDcAlphaQ15 * dcPrevOut_) >> 15);
            dcPrevIn_ = x;
            dcPrevOut_ = y;
            x = y;
        }
        int32_t s = (shift >= 0) ? (x >> shift) : (x << -shift);
        if (s > 32767) {
            s = 32767;
            ++clipCount_;
        } else if (s < -32768) {
            s = -32768;
            ++clipCount_;
        }
        out[i] = (int16_t)s;
    }
    return true;
}

uint32_t I2sMic::takeClipCount() {
    uint32_t c = clipCount_;
    clipCount_ = 0;
    return c;
}
