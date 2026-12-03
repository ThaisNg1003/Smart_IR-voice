// =============================================================================
//  noise_suppressor.h — Bọc WebRTC fixed-point Noise Suppression (WebRtcNsx)
//  Xử lý đúng 1 khung 10 ms (160 mẫu int16 @ 16 kHz) mỗi lần gọi.
// =============================================================================
#pragma once
#include <stddef.h>
#include <stdint.h>

class NoiseSuppressor {
public:
    NoiseSuppressor() = default;
    ~NoiseSuppressor();
    NoiseSuppressor(const NoiseSuppressor&) = delete;
    NoiseSuppressor& operator=(const NoiseSuppressor&) = delete;

    // sampleRate: 8000/16000/32000/48000 (dùng 16000). policy: 0..3
    bool begin(uint32_t sampleRate, int policy);
    void end();

    // in/out: mỗi mảng frameSamples() mẫu. in và out có thể trùng nhau.
    void process(const int16_t* in, int16_t* out);

    size_t frameSamples() const { return frameSamples_; }
    bool ready() const { return handle_ != nullptr; }

private:
    void* handle_ = nullptr;   // NsxHandle*
    size_t frameSamples_ = 0;
};
