// Gửi câu lệnh gõ tay lên bộ trung tâm. Giọng nói đi đường riêng: micro ESP32-S3 → Pi nhận dạng → sự kiện "voice".
import { api } from './api.js';

/** Gửi câu tới bộ trung tâm. source: typed | voice. deviceId: thiết bị đang mở (khi câu khớp nhiều thiết bị). */
export function sendText(text, source, deviceId) {
  return api('POST', '/api/voice/text', { text, source, device_id: deviceId || undefined }, 60000);
}
