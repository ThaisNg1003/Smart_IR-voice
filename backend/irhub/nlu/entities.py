# Bản sao nguyên văn của nlu/entity_extractor.py (bộ regex của người dùng, 03/12/2026). Sửa ở nlu/ rồi chép lại đây.
# Chỉ dùng để ghi kết quả {intent, entities} (log, API, giao diện). Quyết định phát lệnh vẫn do rules.py + voice.py,
# nên thay đổi trong file này không làm đổi lệnh IR được phát.
"""
Bộ bóc tách thực thể (entity) cho lệnh Smart Home tiếng Việt, dựa trên regex.

Trả về dict có thể gồm các khóa:
    device   : "LIGHT" | "AC" | "TV" | "PROJECTOR"        (mã chuẩn như CSV)
    location : "phòng_khách", "phòng_ngủ_con", ... | "ALL"
    param    : "temperature" | "brightness" | "volume" | "humidity" | "timer" | "channel"
    value    : int  (timer luôn tính bằng phút; brightness/volume/humidity tính bằng %)
"""
import re
import unicodedata

# ==========================================
# 1. CHUẨN HÓA VĂN BẢN
# ==========================================
# Kiểu bỏ dấu cũ ("hoà", "thuý") -> kiểu mới ("hòa", "thúy"), chỉ áp dụng ở cuối từ
# để không làm hỏng các từ như "hoàng", "quý".
_OLD_TONE = {
    "oà": "òa", "oá": "óa", "oả": "ỏa", "oã": "õa", "oạ": "ọa",
    "oè": "òe", "oé": "óe", "oẻ": "ỏe", "oẽ": "õe", "oẹ": "ọe",
    "uỳ": "ùy", "uý": "úy", "uỷ": "ủy", "uỹ": "ũy", "uỵ": "ụy",
}
_OLD_TONE_RE = re.compile(r"(?<!q)(" + "|".join(_OLD_TONE) + r")(?!\w)")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text).lower()
    text = _OLD_TONE_RE.sub(lambda m: _OLD_TONE[m.group(1)], text)
    text = re.sub(r"[^\w%:\s-]", " ", text)   # bỏ dấu câu, giữ % : -
    return re.sub(r"\s+", " ", text).strip()


def _alt(words) -> str:
    """Tạo nhóm regex, cụm dài đứng trước để khớp 'phòng ngủ con' trước 'phòng ngủ'."""
    return "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))


# ==========================================
# 2. THIẾT BỊ
# ==========================================
DEVICE_SYNONYMS = {
    "AC": ["máy điều hòa", "điều hòa", "máy lạnh", "quạt điều hòa", "quạt máy lạnh"],
    "TV": ["tivi", "ti vi", "ti-vi", "tv"],
    "PROJECTOR": ["máy chiếu", "projector"],
    "LIGHT": ["bóng đèn", "đèn"],
}
_DEVICE_LOOKUP = {w: code for code, ws in DEVICE_SYNONYMS.items() for w in ws}
_DEVICE_RE = re.compile(r"(?<!\w)(" + _alt(_DEVICE_LOOKUP) + r")(?!\w)")

# ==========================================
# 3. VỊ TRÍ
# ==========================================
LOCATIONS = [
    "phòng khách", "phòng ngủ", "phòng ngủ con", "phòng ngủ chính", "phòng họp",
    "phòng giải trí", "phòng ăn", "phòng học", "phòng karaoke", "phòng làm việc",
    "phòng bếp", "phòng chờ", "phòng đào tạo", "phòng chiếu phim", "phòng hội thảo",
    "lớp học", "cầu thang", "nhà vệ sinh", "sân vườn", "hành lang", "sảnh",
    "phòng tắm", "phòng thờ", "lối vào", "gara", "ban công",
]
LOCATION_SYNONYMS = {"nhà bếp": "phòng bếp", "nhà tắm": "phòng tắm", "garage": "gara"}
_LOC_LOOKUP = {**{l: l for l in LOCATIONS}, **LOCATION_SYNONYMS}
_LOC_RE = re.compile(r"(?<!\w)(" + _alt(_LOC_LOOKUP) + r")(?!\w)")
_ALL_RE = re.compile(r"(?<!\w)(tất cả|toàn bộ|mọi|hết các|hết)(?!\w)")

# ==========================================
# 4. SỐ (CHỮ SỐ VÀ SỐ BẰNG CHỮ)
# ==========================================
_DIGITS = {"không": 0, "một": 1, "mốt": 1, "hai": 2, "ba": 3, "bốn": 4, "tư": 4,
           "năm": 5, "lăm": 5, "sáu": 6, "bảy": 7, "tám": 8, "chín": 9}
_NUM_WORD = _alt(list(_DIGITS) + ["mười", "mươi", "trăm", "linh", "lẻ"])
# Một "số" = chuỗi chữ số, hoặc chuỗi từ chỉ số liên tiếp.
NUM = rf"(?:\d+|(?:{_NUM_WORD})(?:\s(?:{_NUM_WORD}))*)"


def words_to_int(s: str):
    """'hai mươi mốt' -> 21, 'chín mươi lăm' -> 95, 'một trăm' -> 100, '45' -> 45."""
    s = s.strip()
    if s.isdigit():
        return int(s)
    total, cur = 0, 0
    for w in s.split():
        if w in _DIGITS:
            cur += _DIGITS[w]
        elif w == "mười":
            cur += 10
        elif w == "mươi":
            cur = (cur or 1) * 10
        elif w == "trăm":
            total += (cur or 1) * 100
            cur = 0
        elif w in ("linh", "lẻ"):
            continue
        else:
            return None
    return total + cur


# ==========================================
# 5. THÔNG SỐ + GIÁ TRỊ
# ==========================================
PERCENT = r"(?:%|phần trăm)"
_RATIO_RE = re.compile(r"\d+\s*:\s*\d+")          # 16:9, 4:3 -> không phải giá trị

# Hẹn giờ: "sau 2 tiếng", "9 giờ", "nửa tiếng", "ba giờ rưỡi", "40 phút"
_DURATION_RE = re.compile(
    rf"(?<!\w)(?:(nửa)|({NUM}))\s*(phút|giờ|tiếng)(\s*rưỡi)?(?!\w)")
_CHANNEL_RE = re.compile(rf"(?<!\w)(?:kênh|số)\s(?:số\s)?({NUM})(?!\w)")
_DEGREE_RE = re.compile(rf"(?<!\w)({NUM})\s*độ(?!\s*(?:sáng|ẩm))(?!\w)")
_PERCENT_RE = re.compile(rf"(?<!\w)({NUM})\s*{PERCENT}")
# Số trần đứng sau giới từ chỉ mức: "âm lượng máy chiếu ở 90", "lên 30"
_BARE_RE = re.compile(rf"(?<!\w)(?:ở|về|lên|xuống|thành|là|còn|mức|bớt|thêm)\s(?:mức\s)?(\d+)(?!\w)")
_ANY_DIGITS_RE = re.compile(r"(?<!\w)(\d+)(?!\w)")    # "âm lượng tivi 55"

def _w(pattern: str) -> re.Pattern:
    """Regex khớp nguyên từ (không khớp giữa chừng một từ khác)."""
    return re.compile(rf"(?<!\w)(?:{pattern})(?!\w)")


# Thông số dạng mức (đi với SET_VALUE / INCREASE_VALUE / DECREASE_VALUE / CHECK_STATUS).
# Thứ tự = độ ưu tiên khi câu có nhiều dấu hiệu.
_LEVEL_RULES = [
    ("humidity", _w(r"độ ẩm|ẩm")),
    ("volume", _w(r"âm lượng|volume|tiếng|âm thanh|to|nhỏ tiếng")),
    ("brightness", _w(r"độ sáng|sáng|tối|mờ|dịu|chói")),
    ("temperature", _w(r"nhiệt độ|độ c|độ|lạnh|nóng|ấm|mát")),
]
# Câu hỏi trạng thái chỉ mang thông số khi hỏi rõ về mức ("mấy độ", "bao nhiêu phần trăm"),
# còn "đèn còn sáng không" là hỏi bật/tắt.
_STATUS_RULES = [
    ("humidity", _w(r"độ ẩm")),
    ("volume", _w(r"âm lượng|volume")),
    ("brightness", _w(r"độ sáng|sáng bao nhiêu|sáng mấy")),
    ("temperature", _w(r"nhiệt độ|mấy độ|bao nhiêu độ")),
    ("channel", _w(r"kênh")),
]
_TIMER_HINT = _w(r"hẹn giờ|hẹn|timer|tự động tắt|tự động bật|tự tắt|tự bật")
_CHANGE_HINT = _w(r"tăng|giảm|hạ|nâng|hơn|lên|xuống|bớt|thêm|dịu|mờ|to|nhỏ|quá")
# Các cụm có chữ "độ"/"sáng" nhưng không phải thông số
_NOT_PARAM = _w(r"nhiệt độ màu|chế độ|tốc độ|ban ngày|ánh sáng")
_SUFFIX_DEFAULT = {"LIGHT": "brightness", "AC": "temperature",
                   "TV": "volume", "PROJECTOR": "volume"}

# Intent nào mang thông số (đúng như cách CSV gán nhãn)
LEVEL_INTENTS = {"SET_VALUE", "INCREASE_VALUE", "DECREASE_VALUE"}
PARAM_INTENTS = LEVEL_INTENTS | {"CHECK_STATUS", "SET_TIMER", "SET_CHANNEL"}


def _first_rule(text: str, rules):
    text = _NOT_PARAM.sub(" ", text)
    for name, rx in rules:
        if rx.search(text):
            return name
    return None


def _detect_level_param(text: str):
    return _first_rule(text, _LEVEL_RULES)


def _detect_param(text: str, intent, device):
    """Có intent thì dựa vào intent; không có thì đoán từ từ khóa."""
    if intent is not None:
        if intent == "SET_TIMER":
            return "timer"
        if intent == "SET_CHANNEL":
            return "channel"
        if intent in LEVEL_INTENTS:
            return _detect_level_param(text) or _SUFFIX_DEFAULT.get(device)
        if intent == "CHECK_STATUS":
            return _first_rule(text, _STATUS_RULES)
        return None
    # Không có intent: đoán theo từ khóa, chỉ nhận khi đủ rõ
    if _TIMER_HINT.search(text) or (_DURATION_RE.search(text) and _w("sau").search(text)):
        return "timer"
    if _CHANNEL_RE.search(text):
        return "channel"
    status = _first_rule(text, _STATUS_RULES[:4])
    if status:
        return status
    if _PERCENT_RE.search(text) or _DEGREE_RE.search(text) or _CHANGE_HINT.search(text):
        return _detect_level_param(text)
    return None


def _duration_minutes(m: re.Match):
    half, num, unit, ruoi = m.groups()
    if half:
        n = 0.5
    else:
        n = words_to_int(num)
        if n is None:
            return None
    minutes = n if unit == "phút" else n * 60
    if ruoi and unit != "phút":
        minutes += 30
    return int(minutes)


def _extract_value(text: str, param):
    clean = _RATIO_RE.sub(" ", text)
    if param == "timer":
        m = _DURATION_RE.search(clean)
        return _duration_minutes(m) if m else None
    if param == "channel":
        m = _CHANNEL_RE.search(clean)
        return words_to_int(m.group(1)) if m else None
    if param == "temperature":
        m = _DEGREE_RE.search(clean)
        return words_to_int(m.group(1)) if m else None
    if param in ("brightness", "volume", "humidity"):
        m = _PERCENT_RE.search(clean) or _BARE_RE.search(clean) or _ANY_DIGITS_RE.search(clean)
        return words_to_int(m.group(1)) if m else None
    return None


# ==========================================
# 6. HÀM CHÍNH
# ==========================================
def extract_entities(text: str, intent: str | None = None) -> dict[str, str | int]:
    """
    intent (tùy chọn): intent đã dự đoán. Khi có intent, `param` chỉ được trả về cho
    các intent cần thông số (SET_VALUE, INCREASE/DECREASE_VALUE, CHECK_STATUS,
    SET_TIMER, SET_CHANNEL) và được suy ra chính xác hơn.
    """
    t = normalize(text)
    entities: dict[str, str | int] = {}

    # "chế độ tiết kiệm bóng đèn" là bóng đèn của máy chiếu, không phải thiết bị đèn
    t_dev = re.sub(r"tiết kiệm bóng đèn", "tiết kiệm", t)
    m = _DEVICE_RE.search(t_dev)
    if m:
        entities["device"] = _DEVICE_LOOKUP[m.group(1)]

    m = _LOC_RE.search(t)
    if m:
        entities["location"] = _LOC_LOOKUP[m.group(1)].replace(" ", "_")
    elif _ALL_RE.search(t):
        entities["location"] = "ALL"

    param = _detect_param(t, intent, entities.get("device"))
    # Lệnh ghép ("bật điều hòa lên 26 độ"): intent khác nhưng có số kèm đơn vị rõ ràng
    if param is None and (_DEGREE_RE.search(_NOT_PARAM.sub(" ", t)) or _PERCENT_RE.search(t)):
        param = _detect_level_param(t) or _SUFFIX_DEFAULT.get(entities.get("device"))
    if param:
        entities["param"] = param
        value = _extract_value(t, param)
        if value is not None:
            entities["value"] = value

    return entities


if __name__ == "__main__":
    import json
    for s in ["tắt máy lạnh phòng ngủ con", "hẹn giờ tắt tivi sau 2 tiếng",
              "chỉnh tốc độ quạt điều hòa lên mức mạnh",
              "đổi tỷ lệ khung hình máy chiếu sang 16:9",
              "xem kênh mười lăm trên tivi", "tắt điều hoà sau ba giờ rưỡi",
              "hãy bật điều hòa phòng khách lên 26 độ giúp mình"]:
        print(s, "->", json.dumps(extract_entities(s), ensure_ascii=False))
