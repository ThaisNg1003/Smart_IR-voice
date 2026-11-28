"""Cấu hình đọc từ biến môi trường hoặc file backend/.env (xem .env.example)."""
import os

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_DIR = os.path.dirname(BACKEND_DIR)


def _load_dotenv(path):
    """Đọc file .env đơn giản (KEY=VALUE), không ghi đè biến đã có trong môi trường."""
    if not os.path.exists(path):
        return
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            k, v = line.split('=', 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv(os.path.join(BACKEND_DIR, '.env'))


def _bool(name, default):
    return os.getenv(name, str(default)).strip().lower() in ('1', 'true', 'yes', 'on')


class Config:
    HOST = os.getenv('IRHUB_HOST', '0.0.0.0')
    PORT = int(os.getenv('IRHUB_PORT', '8000'))
    DB_PATH = os.getenv('IRHUB_DB', os.path.join(BACKEND_DIR, 'data', 'irhub.db'))
    WEB_DIR = os.getenv('IRHUB_WEB', os.path.join(PROJECT_DIR, 'web'))

    # 1 = chạy trên máy tính không cần phần cứng: bộ phát ESP8266, mắt thu IR, module giọng nói đều giả lập.
    # 0 = chạy thật trên Raspberry Pi: mắt thu và mắt phát gắn trên Pi (/dev/lirc), ESP8266 qua MQTT, micro ESP32-S3.
    SIMULATE = _bool('IRHUB_SIMULATE', True)
    SEED_DEMO = _bool('IRHUB_SEED_DEMO', SIMULATE)   # tạo dữ liệu mẫu khi CSDL trống

    MQTT_HOST = os.getenv('MQTT_HOST', 'localhost')
    MQTT_PORT = int(os.getenv('MQTT_PORT', '1883'))
    MQTT_USER = os.getenv('MQTT_USER', '')
    MQTT_PASS = os.getenv('MQTT_PASS', '')
    MQTT_PREFIX = os.getenv('MQTT_PREFIX', 'irhub')

    # Mắt thu VS1838B: driver nhân Linux gpio-ir (dtoverlay=gpio-ir,gpio_pin=17) tạo /dev/lirc thu.
    IR_RX_DEVICE = os.getenv('IR_RX_DEVICE', '').strip()   # trống = tự tìm /dev/lirc thu
    IR_TX_DEVICE = os.getenv('IR_TX_DEVICE', '').strip()   # trống = tự tìm /dev/lirc phát
    IR_END_GAP_MS = int(os.getenv('IR_END_GAP_MS', '50'))  # im bao lâu thì hết một lần bấm
    # Bộ phát ảo "pi-local": phát ngay trên Pi qua module IR 360° (dtoverlay=gpio-ir-tx,gpio_pin=18).
    # Mặc định bật khi chạy thật, tắt khi giả lập (để dữ liệu mẫu giữ nguyên 4 bộ phát giả).
    PI_LOCAL_TX = _bool('PI_LOCAL_TX', not SIMULATE)
    PI_LOCAL_ID = 'pi-local'
    ESP_MAX_RAW = int(os.getenv('ESP_MAX_RAW', '1024'))    # mã RAW dài hơn không gửi sang ESP8266 (bộ đệm 1024)

    ACK_TIMEOUT_S = float(os.getenv('ACK_TIMEOUT_S', '3'))
    # Một thao tác cần nhiều lần bấm (vd 25°C → 22°C = 3 lần Nhiệt độ −): nghỉ giữa hai lần để thiết bị kịp nhận
    ACTION_GAP_MS = int(os.getenv('ACTION_GAP_MS') or os.getenv('VOICE_REPEAT_GAP_MS') or '350')
    # Điều hòa dựng mã theo trạng thái (ac_codec): mỗi thao tác phát lặp lại mã N lần cho chắc (bộ phát yếu, điều hòa
    # ở xa). Mã mang đủ trạng thái nên nhận trùng không làm sai (Bật 26°C ×3 vẫn là Bật 26°C).
    AC_REPEAT = max(1, int(os.getenv('AC_REPEAT', '3')))
    SLAVE_STALE_S = int(os.getenv('SLAVE_STALE_S', '90'))   # quá lâu không có status → coi là mất kết nối
    # Status 30 s/lần chỉ cập nhật bộ nhớ; ghi xuống thẻ nhớ khi có thay đổi hoặc tối đa mỗi SLAVE_DB_REFRESH_S giây
    SLAVE_DB_REFRESH_S = int(os.getenv('SLAVE_DB_REFRESH_S', '600'))
    BACKUP_KEEP = int(os.getenv('IRHUB_BACKUP_KEEP', '7'))   # số bản sao lưu tự động hằng ngày giữ lại (0 = tắt)
    LEARN_CAPTURES = int(os.getenv('LEARN_CAPTURES', '3'))
    LEARN_TIMEOUT_S = int(os.getenv('LEARN_TIMEOUT_S', '15'))
    LEARN_MIN_MATCH = int(os.getenv('LEARN_MIN_MATCH', '90'))  # % độ khớp tối thiểu giữa các lần thu

    # Giọng nói offline: micro ESP32-S3 → backend/voice_service.py (nhận dạng) → backend/irhub/nlu (hiểu câu)
    VOICE_NLU = _bool('VOICE_NLU', True)               # 0 = không dùng mô hình intent, chỉ so khớp từ khóa + chốt an toàn
    NLU_MODEL = os.path.expanduser(os.getenv('NLU_MODEL', '').strip()) or None    # trống = irhub/nlu/intent_model.json
    SHERPA_MODEL = os.path.expanduser(os.getenv('SHERPA_MODEL', '').strip() or '~/models/zipformer-vi-30M-int8')
    VOICE_LEVEL = int(os.getenv('VOICE_LEVEL', '400'))            # mức âm tối thiểu coi là tiếng nói
    # Micro di động ESP32-S3 + INMP441 (firmware Edge Node): nối WebSocket tới Pi, nhấn giữ nút GPIO7 trên ESP để nói,
    # gửi PCM 16-bit mono. Pi không gắn micro.
    VOICE_WS_PORT = int(os.getenv('VOICE_WS_PORT', '') or 8765)
    VOICE_WS_RATE = int(os.getenv('VOICE_WS_RATE', '16000'))
    VOICE_WS_GAIN = float(os.getenv('VOICE_WS_GAIN', '2'))      # ESP sau giảm ồn NSx ra khá nhỏ (đo 28/11: tiếng nói 300–650)
    VOICE_WS_MAX_S = float(os.getenv('VOICE_WS_MAX_S', '10'))      # nhấn giữ lâu hơn thì chỉ lấy ngần này giây
    VOICE_WS_DUMP = os.path.expanduser(os.getenv('VOICE_WS_DUMP', '').strip())   # thư mục lưu mỗi câu ra WAV để kiểm tra

    # Mã PIN đăng nhập giao diện web và API (4–12 chữ số). Để trống = không cần đăng nhập.
    PIN = os.getenv('IRHUB_PIN', '').strip()

    VERSION = '2.0.0'
