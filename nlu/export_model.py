"""Xuất intent_classification.joblib (do train_model.py tạo) ra JSON cho Pi, và chứng minh hai bản cho kết quả như nhau.

    cd nlu && python train_model.py && python export_model.py

Cần pandas, scikit-learn, joblib (môi trường huấn luyện), KHÔNG cần trên backend.
"""
import argparse
import collections
import csv
import json
import os
import re
import sys

import joblib
from sklearn.model_selection import train_test_split

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(os.path.dirname(HERE), 'backend')
sys.path.insert(0, os.path.join(BACKEND, 'irhub'))        # chỉ lấy gói nlu, không kéo Flask vào môi trường huấn luyện
from nlu import model as runtime  # noqa: E402
from nlu.textnorm import fold, nfc  # noqa: E402

# Cụm từ của các luật an toàn mà bộ dữ liệu ít có, thêm vào bảng thêm dấu
EXTRA = '''đừng tắt|đừng bật|đừng có bật|đừng có tắt|không bật|không tắt|không được tắt|không được bật|không cần bật
tắt chưa|bật chưa|bật rồi|tắt rồi|có bật không|có tắt không|được không|đã tắt|đã bật|vừa tắt|vừa bật|tất cả|tắt hết
tắt tất cả|bật tất cả|gió mạnh|gió vừa|gió nhẹ|gió tự động|chế độ sưởi|hút ẩm|điều hòa|máy lạnh|lạnh hơn|mát hơn|ấm hơn
nóng quá|lạnh quá|nửa tiếng|sau nửa tiếng|sau 30 phút|phút nữa|hẹn giờ|lúc 22 giờ|nếu|ngày mai|thiết bị'''.replace('\n', '|').split('|')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--joblib', default='intent_classification.joblib')
    ap.add_argument('--csv', default=os.path.join(HERE, 'smart_home_intent_dataset.csv'))
    ap.add_argument('--out', default=runtime.PATH)
    ap.add_argument('--fixture', default=os.path.join(BACKEND, 'tests', 'data', 'nlu_parity.json'))
    a = ap.parse_args()

    pipe = joblib.load(a.joblib)
    vec, clf = pipe.named_steps['vectorizer'], pipe.named_steps['classifier']
    assert vec.token_pattern == runtime.TOKEN.pattern and vec.ngram_range == (1, 1) and vec.norm == 'l2'
    assert not vec.sublinear_tf and vec.lowercase and vec.stop_words is None
    with open(a.csv, encoding='utf-8', newline='') as f:
        rows = list(csv.DictReader(f))
    X, y = [r['text'] for r in rows], [r['intent'] for r in rows]
    train, test, _, y_test = train_test_split(X, y, test_size=0.2, random_state=42, stratify=y)   # như train_model.py

    words, pairs = collections.Counter(), collections.Counter()
    for text in train + [p for p in EXTRA for _ in range(3)]:      # chỉ dùng phần huấn luyện
        toks = re.findall(r'\w+', nfc(text))
        words.update(toks)
        pairs.update('%s %s' % p for p in zip([''] + toks, toks))
    data = {'classes': clf.classes_.tolist(), 'vocab': [str(w) for w in vec.get_feature_names_out()],
            'idf': vec.idf_.tolist(), 'coef': clf.coef_.tolist(), 'intercept': clf.intercept_.tolist(),
            'words': dict(sorted(words.items())), 'pairs': dict(sorted(pairs.items()))}
    tmp = a.out + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, separators=(',', ':'))

    with open(tmp, encoding='utf-8') as f:
        m = runtime.IntentModel(json.load(f))
    want, want_scores = pipe.predict(X), pipe.decision_function(X)
    same = sum(m.predict(t)[0] == w for t, w in zip(X, want))
    worst = max(abs(p - q) for t, row in zip(X, want_scores) for p, q in zip(m.scores(t), row.tolist()))
    print('JSON = joblib: %d/%d câu cùng intent, lệch điểm lớn nhất %.2e' % (same, len(X), worst))
    if same != len(X) or worst > 1e-9:
        os.remove(tmp)
        sys.exit('KHÔNG khớp, không ghi mô hình.')
    os.replace(tmp, a.out)

    acc = lambda texts: sum(m.predict(t)[0] == g for t, g in zip(texts, y_test)) / len(test)  # noqa: E731
    bare = [fold(t) for t in test]
    print('842 câu để riêng: có dấu %.4f · không dấu %.4f · không dấu + tự thêm dấu %.4f'
          % (acc(test), acc(bare), acc([m.restore(t) for t in bare])))
    sample = test[::14]
    scores = pipe.decision_function(sample)
    with open(a.fixture, 'w', encoding='utf-8') as f:
        json.dump([{'text': t, 'intent': str(pipe.predict([t])[0]), 'scores': s.tolist()} for t, s in zip(sample, scores)],
                  f, ensure_ascii=False)
    print('Đã ghi %s (%d KB)' % (a.out, os.path.getsize(a.out) // 1024))


if __name__ == '__main__':
    main()
