# Mô hình hiểu câu lệnh

TF-IDF + LinearSVC, 24 ý định. Pi chạy bản JSON bằng Python thuần (`backend/irhub/nlu/`), không cần scikit-learn.

| File | Dùng để |
|---|---|
| `train_model.py`, `load_model.py`, `smart_home_intent_dataset.csv` | File gốc, không sửa |
| `intent_classification.joblib` | Kết quả `train_model.py` (23/11/2026) |
| `export_model.py` | joblib → `backend/irhub/nlu/intent_model.json`. Không trùng scikit-learn 100 % thì không ghi |
| `evaluate.py` | Chấm cả đường hiểu câu, không phát IR. `--quick`, `--show`, `--no-nlu`, `--db <irhub.db>` |
| `cases*.csv` | Câu thử tự viết (không dùng để huấn luyện) |

## Huấn luyện lại

```bash
python3 -m venv ~/venv-train && ~/venv-train/bin/pip install -r ~/ir-control/nlu/requirements-train.txt
cd ~/ir-control/nlu
~/venv-train/bin/python train_model.py
~/venv-train/bin/python export_model.py
../backend/.venv/bin/python evaluate.py --show      # NHẦM phải bằng 0
cd ../backend && .venv/bin/python -m pytest -q
sudo systemctl restart irhub
```

Câu hệ thống chưa hiểu: Lịch sử › dòng "Không hiểu", hoặc
`sqlite3 ~/ir-control/backend/data/irhub.db "SELECT text FROM history WHERE status='not_understood' ORDER BY at DESC LIMIT 50"`.
Thêm từ mới cho một thao tác: ngoài dữ liệu còn phải thêm vào `WORDS` trong `backend/irhub/nlu/rules.py`, vì câu có từ lạ
sẽ bị hỏi lại chứ không phát.

## Kết quả đo ngày 23/11/2026

| Phép đo | Kết quả |
|---|---|
| `train_model.py`, 842 câu để riêng | 98,57 % đúng ý định |
| JSON so với scikit-learn | 4209/4209 trùng, lệch điểm ≤ 1,4e-15 |
| 842 câu đó bỏ dấu → tự thêm dấu | 34,56 % → 98,22 % |
| Cả đường hiểu câu, 4209 câu, nhà mẫu (điều hòa + tivi + máy chiếu) | 0 phát nhầm; 99,2 % trong 1295 câu nhà đó làm được |
| Cùng phép đo, cấu hình nhà thật (một điều hòa) | 0 phát nhầm; 430/430 câu nhà đó làm được |
| Bộ câu mới 1, lần chạy đầu | 81,6 %, **5 phát nhầm** (sau đó siết luật) |
| Bộ câu mới 2, lần chạy đầu | 94,4 %, 0 phát nhầm |
| Bộ câu mới 3, lần chạy đầu | 97,4 %, 0 phát nhầm |

Điểm trên bộ dữ liệu lạc quan: luật được viết khi đã xem dữ liệu, và dữ liệu có nhiều câu gần giống nhau. Ba bộ câu mới
do cùng người viết luật soạn. Số cho báo cáo nên đo lại bằng 50 câu nói thật qua micro.
