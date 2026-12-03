import json
import joblib
from typing import cast

from entity_extractor import extract_entities


# ==========================================
# 1. TẢI MÔ HÌNH ĐÃ LƯU
# ==========================================
MODEL_PATH = "intent_classification.joblib"
intent_classifier = joblib.load(MODEL_PATH)
print(f"Đã tải mô hình từ file: {MODEL_PATH}")
print()


# ==========================================
# 2. BỘ BÓC TÁCH THỰC THỂ (REGEX)
# ==========================================
# Xem entity_extractor.py: device, location, param, value


# ==========================================
# 3. PIPELINE XỬ LÝ LỆNH
# ==========================================
def parse_command(command: str) -> dict[str, object]:
    """
    Nhận vào một câu lệnh thô, trả về JSON chứa Intent và Entities
    """
    predicted_intent = cast(
        str, intent_classifier.predict([command])[0]
    )
    # Truyền intent vào để bộ regex biết câu có cần thông số (param/value) hay không
    extracted_entities = extract_entities(command, predicted_intent)
    
    return {
        "raw_command": command,
        "intent": predicted_intent,
        "entities": extracted_entities
    }


# ==========================================
# 4. SỬ DỤNG
# ==========================================
if __name__ == "__main__":
    print("=== HỆ THỐNG NHẬN DIỆN LỆNH SMART HOME ===")
    print("Nhập 'quit' để thoát.\n")
    
    while True:
        command = input("Nhập lệnh: ").strip()
        if command.lower() == "quit":
            print("Tạm biệt!")
            break
        if not command:
            continue
            
        result = parse_command(command)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        print()
