# Mô hình hiểu câu lệnh

TF-IDF + LinearSVC, 24 ý định. Pi chạy bản JSON bằng Python thuần (`backend/irhub/nlu/`), không cần scikit-learn.

| File | Dùng để |
|---|---|
| `train_model.py`, `load_model.py`, `entity_extractor.py`, `evaluate_entities.py`, `smart_home_intent_dataset.csv` | File gốc của người dùng (bản 03/12/2026), không sửa. Bản 23/11 nằm trong bản sao lưu `~/backup/ir-control-truoc-don-*.tar.gz` |
| `entity_extractor.py` | Regex bóc device, location, param, value. Pi dùng bản sao `backend/irhub/nlu/entities.py` (sửa ở đây rồi chép sang) để trả `{intent, entities}` trong log và `POST /api/voice/text`; KHÔNG dùng để chọn lệnh phát |
| `evaluate_entities.py` | So `entity_extractor` với nhãn CSV (cần pandas, chạy bằng `~/venv-train`) |
| `intent_classification.joblib` | Kết quả `train_model.py`. Huấn luyện lại ngày 03/12/2026 bằng bản mới (scikit-learn 1.9.1, `~/venv-train`): 98,57 %, xuất ra `intent_model.json` trùng từng byte với bản 23/11 vì dữ liệu và `random_state` không đổi |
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

## Bộ bóc tách thực thể, đo trên Pi ngày 03/12/2026

| Phép đo | Kết quả |
|---|---|
| `entity_extractor`, truyền intent theo nhãn CSV, 4209 câu | device / location / param / value khớp nhãn 100 % |
| Cùng phép đo, không truyền intent | param 95,6 % (thừa 172, sót 12); device, location, value 100 % (value sót 2) |
| Giá trị Pi tự bóc (rules.py) trên 349 câu điều hòa / tivi / máy chiếu có phòng mà nhà mẫu có | 340 khớp nhãn; 9 câu "tăng âm lượng thêm 15–25 %" Pi cố ý bấm tối đa 10 nấc |
| `evaluate.py` sau khi gắn entities vào kết quả | không đổi, NHẦM 0; 328 pytest đạt |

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
