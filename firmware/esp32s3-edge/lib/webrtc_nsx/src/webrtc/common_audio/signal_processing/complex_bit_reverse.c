/*
 *  Copyright (c) 2012 The WebRTC project authors. All Rights Reserved.
 *
 *  Use of this source code is governed by a BSD-style license
 *  that can be found in the LICENSE file in the root of the source
 *  tree. An additional intellectual property rights grant can be found
 *  in the file PATENTS.  All contributing project authors may
 *  be found in the AUTHORS file in the root of the source tree.
 */

/*
 * WebRtcSpl_ComplexBitReverse(): bản C tổng quát của WebRTC. Bản gốc có thêm bảng chỉ số tính sẵn
 * cho stages = 7 và 8 (chỉ để chạy nhanh hơn); ở đây dùng vòng lặp tổng quát cho mọi stages, kết quả như nhau.
 * Viết lại cho bản ESP32-S3 (thiếu file gốc khi chép).
 */

#include "webrtc/common_audio/signal_processing/include/signal_processing_library.h"

void WebRtcSpl_ComplexBitReverse(int16_t* __restrict complex_data, int stages) {
  int m = 0, mr = 0, l = 0;
  int n = 1 << stages;
  int nn = n - 1;

  /* Decimation in time - re-order data */
  for (m = 1; m <= nn; ++m) {
    /* Load the 16-bit real and imaginary parts together as one 32-bit word. */
    int32_t* complex_data_ptr = (int32_t*)complex_data;
    int32_t temp = 0;

    /* Find out indexes that are bit-reversed. */
    l = n;
    do {
      l >>= 1;
    } while (l > nn - mr);
    mr = (mr & (l - 1)) + l;

    if (mr <= m) {
      continue;
    }

    /* Swap the elements with bit-reversed indexes. */
    temp = complex_data_ptr[m];  /* Real and imaginary */
    complex_data_ptr[m] = complex_data_ptr[mr];
    complex_data_ptr[mr] = temp;
  }
}
