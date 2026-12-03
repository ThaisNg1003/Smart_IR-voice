"""
Đo độ chính xác của entity_extractor so với nhãn có sẵn trong smart_home_intent_dataset.csv.

Chạy:
    python evaluate_entities.py                       # dùng file mặc định
    python evaluate_entities.py data.csv model.joblib -v

Ba chế độ:
    - không intent  : extract_entities(text)
    - intent nhãn   : extract_entities(text, intent_trong_csv)
    - intent dự đoán: extract_entities(text, model.predict(text))  (nếu có file .joblib)
"""
import os
import sys
from collections import Counter

import pandas as pd

from entity_extractor import extract_entities

args = [a for a in sys.argv[1:] if not a.startswith("-")]
CSV = args[0] if len(args) > 0 else "smart_home_intent_dataset.csv"
MODEL = args[1] if len(args) > 1 else "intent_classification.joblib"
VERBOSE = "-v" in sys.argv
FIELDS = ("device", "location", "param", "value")

df = pd.read_csv(CSV)


def gold(row, field):
    v = row[field]
    if pd.isna(v):
        return None
    if field == "location":
        return v if v == "ALL" else v.replace(" ", "_")
    if field == "value":
        return int(float(str(v).rstrip("*")))
    return v


def evaluate(name, intents):
    stats = {f: Counter() for f in FIELDS}
    errors = {f: [] for f in FIELDS}
    for (_, row), intent in zip(df.iterrows(), intents):
        pred = extract_entities(row["text"], intent)
        for f in FIELDS:
            g, p = gold(row, f), pred.get(f)
            if g == p:
                stats[f]["tp" if g is not None else "tn"] += 1
            else:
                stats[f]["miss" if p is None else ("spurious" if g is None else "wrong")] += 1
                errors[f].append((row["text"], row["intent"], g, p))

    print(f"\n=== {name} ===")
    print(f"{'entity':<9} {'có nhãn':>8} {'đúng':>6} {'recall':>7} {'sai':>5} {'sót':>5} {'thừa':>5} {'đúng cả câu':>12}")
    for f, c in stats.items():
        labeled = c["tp"] + c["miss"] + c["wrong"]
        acc = (c["tp"] + c["tn"]) / len(df)
        print(f"{f:<9} {labeled:>8} {c['tp']:>6} {c['tp']/labeled:>7.1%} "
              f"{c['wrong']:>5} {c['miss']:>5} {c['spurious']:>5} {acc:>12.1%}")
    if VERBOSE:
        for f, errs in errors.items():
            print(f"--- {f}: {len(errs)} lỗi ---")
            for e in errs[:30]:
                print("  ", e)


evaluate("không truyền intent", [None] * len(df))
evaluate("intent theo nhãn CSV", df["intent"].tolist())
if os.path.exists(MODEL):
    import joblib
    model = joblib.load(MODEL)
    evaluate("intent do mô hình dự đoán", list(model.predict(df["text"].values)))
