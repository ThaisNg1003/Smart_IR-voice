#include "noise_suppressor.h"

#include <string.h>

#include "webrtc/modules/audio_processing/ns/include/noise_suppression_x.h"

NoiseSuppressor::~NoiseSuppressor() { end(); }

bool NoiseSuppressor::begin(uint32_t sampleRate, int policy) {
    end();
    // NSx xử lý tối đa 160 mẫu/band; 32/48 kHz cần chia band — không dùng ở đây.
    if (sampleRate != 8000 && sampleRate != 16000) return false;

    NsxHandle* h = WebRtcNsx_Create();
    if (h == nullptr) return false;
    if (WebRtcNsx_Init(h, sampleRate) != 0 || WebRtcNsx_set_policy(h, policy) != 0) {
        WebRtcNsx_Free(h);
        return false;
    }
    handle_ = h;
    frameSamples_ = sampleRate / 100;  // 10 ms
    return true;
}

void NoiseSuppressor::end() {
    if (handle_ != nullptr) {
        WebRtcNsx_Free(static_cast<NsxHandle*>(handle_));
        handle_ = nullptr;
    }
    frameSamples_ = 0;
}

void NoiseSuppressor::process(const int16_t* in, int16_t* out) {
    if (handle_ == nullptr) {
        if (in != out) memcpy(out, in, frameSamples_ * sizeof(int16_t));
        return;
    }
    // API: mảng con trỏ theo band; 16 kHz chỉ có 1 band.
    const short* inBands[1] = {in};
    short* outBands[1] = {out};
    WebRtcNsx_Process(static_cast<NsxHandle*>(handle_), inBands, 1, outBands);
}
