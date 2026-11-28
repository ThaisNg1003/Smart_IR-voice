import re
import json
import joblib
from typing import cast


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
def extract_entities(text: str) -> dict[str, str | int]:
    text = text.lower()
    entities: dict[str, str | int] = {}
    
    # Trích xuất loại thiết bị
    device_match = re.search(r'(đèn|điều hòa|quạt|tivi)', text)
    if device_match:
        entities['device'] = device_match.group(0)
        
    # Trích xuất vị trí
    location_match = re.search(r'(phòng khách|phòng ngủ|nhà bếp|ban công)', text)
    if location_match:
        entities['location'] = location_match.group(0).replace(" ", "_")
        
    # Trích xuất thông số
    value_match = re.search(r'(\d+)\s*(độ|%)?', text)
    if value_match:
        entities['value'] = int(value_match.group(1))
        
    return entities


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
    extracted_entities = extract_entities(command)
    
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
