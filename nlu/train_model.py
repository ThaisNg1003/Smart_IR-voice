import re
import json
from typing import cast

import pandas as pd
import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.svm import LinearSVC
from sklearn.pipeline import Pipeline
from sklearn.model_selection import train_test_split
from sklearn.metrics import classification_report, accuracy_score

# ==========================================
# 1. CHUẨN BỊ DỮ LIỆU TỪ FILE CSV
# ==========================================
# Đọc dữ liệu từ file CSV
df = pd.read_csv("smart_home_intent_dataset.csv")

# Lấy cột text làm đầu vào (X) và cột intent làm nhãn (y)
X = df["text"].values
y = df["intent"].values

# Chia tập dữ liệu: 80% huấn luyện, 20% kiểm tra
X_train, X_test, y_train, y_test = train_test_split(
    X, y, test_size=0.2, random_state=42, stratify=y
)

print(f"Tổng số mẫu: {len(X)}")
print(f"Tập huấn luyện: {len(X_train)} mẫu")
print(f"Tập kiểm tra: {len(X_test)} mẫu")
print(f"Số lượng intent: {len(set(y))}")
print()

# ==========================================
# 2. XÂY DỰNG MÔ HÌNH INTENT (SVM)
# ==========================================
# Tạo một Pipeline: bước 1 biến text thành vector, bước 2 đưa vào mô hình SVM
# Dùng LinearSVC sẽ nhẹ và suy luận nhanh hơn SVC kernel rbf trên các thiết bị nhúng
intent_classifier = Pipeline([
    ('vectorizer', TfidfVectorizer(lowercase=True)),
    ('classifier', LinearSVC(random_state=42, dual=False))
])

# Tiến hành huấn luyện mô hình
intent_classifier.fit(X_train, y_train)  # pyright: ignore[reportUnknownMemberType]

# ==========================================
# 2.1. ĐÁNH GIÁ MÔ HÌNH TRÊN TẬP KIỂM TRA
# ==========================================
y_pred = intent_classifier.predict(X_test)  # pyright: ignore[reportUnknownMemberType]
print("--- KẾT QUẢ ĐÁNH GIÁ MÔ HÌNH ---")
print(f"Accuracy: {accuracy_score(y_test, y_pred):.4f}")
print()
print(classification_report(y_test, y_pred))

# ==========================================
# 2.2. LƯU MÔ HÌNH ĐÃ HUẤN LUYỆN
# ==========================================
MODEL_PATH = "intent_classification.joblib"
joblib.dump(intent_classifier, MODEL_PATH)
print(f"\nĐã lưu mô hình vào file: {MODEL_PATH}")

# ==========================================
# 3. XÂY DỰNG BỘ BÓC TÁCH THỰC THỂ (REGEX)
# ==========================================
def extract_entities(text: str) -> dict[str, str | int]:
    text = text.lower()
    entities: dict[str, str | int] = {}
    
    # 3.1. Trích xuất loại thiết bị
    device_match = re.search(r'(đèn|điều hòa|quạt|tivi)', text)
    if device_match:
        entities['device'] = device_match.group(0)
        
    # 3.2. Trích xuất vị trí
    location_match = re.search(r'(phòng khách|phòng ngủ|nhà bếp|ban công)', text)
    if location_match:
        entities['location'] = location_match.group(0).replace(" ", "_")
        
    # 3.3. Trích xuất thông số (ví dụ: nhiệt độ, độ ẩm, phần trăm)
    # Tìm các con số đứng trước chữ "độ" hoặc "%" hoặc đứng một mình ở cuối câu
    value_match = re.search(r'(\d+)\s*(độ|%)?', text)
    if value_match:
        entities['value'] = int(value_match.group(1)) # Chỉ lấy phần số nguyên
        
    return entities

# ==========================================
# 4. TỔNG HỢP PIPELINE XỬ LÝ (NLU ENGINE)
# ==========================================
def parse_command(command: str) -> dict[str, object]:
    """
    Hàm nhận vào một câu lệnh thô, trả về JSON chứa Intent và Entities
    """
    # Bước 1: Dự đoán Intent
    predicted_intent = cast(
        str, intent_classifier.predict([command])[0]  # pyright: ignore[reportUnknownMemberType]
    )
    
    # Bước 2: Bóc tách Entities
    extracted_entities = extract_entities(command)
    
    # Bước 3: Gom kết quả
    return {
        "raw_command": command,
        "intent": predicted_intent,
        "entities": extracted_entities
    }

# ==========================================
# 5. CHẠY THỬ NGHIỆM (TESTING)
# ==========================================
if __name__ == "__main__":
    # Các câu lệnh chưa từng xuất hiện trong tập huấn luyện
    test_commands = [
        "hãy bật điều hòa phòng khách lên 26 độ giúp mình",
        "tắt quạt ở phòng ngủ đi",
        "xem cho tôi trạng thái của đèn ban công"
    ]

    print("--- KẾT QUẢ PHÂN TÍCH LỆNH ---")
    for cmd in test_commands:
        output = parse_command(cmd)
        print(json.dumps(output, ensure_ascii=False, indent=2))