"""Chạy mô hình TF-IDF + LinearSVC đã xuất ra JSON (nlu/export_model.py), cho kết quả y hệt scikit-learn."""
import json
import math
import os
import re
from functools import lru_cache

from .textnorm import fold, has_accent, nfc

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'intent_model.json')
TOKEN = re.compile(r'(?u)\b\w\w+\b')           # token_pattern mặc định của TfidfVectorizer


class IntentModel:
    def __init__(self, data):
        self.classes = data['classes']
        self.index = {w: i for i, w in enumerate(data['vocab'])}
        self.idf, self.coef, self.intercept = data['idf'], data['coef'], data['intercept']
        n, k = len(self.index), len(self.classes)
        if k < 2 or len(self.idf) != n or len(self.intercept) != k or len(self.coef) != k or any(len(r) != n for r in self.coef):
            raise ValueError('kích thước mô hình không khớp')
        self.uni = data['words']                # từ có dấu → số lần gặp
        self.bi = data['pairs']                 # "từ1 từ2" → số lần gặp
        self.total = float(sum(self.uni.values())) or 1.0
        self.forms = {}
        for w in self.uni:
            self.forms.setdefault(fold(w), []).append(w)

    def scores(self, text):
        tf = {}
        for tok in TOKEN.findall(text.lower()):
            i = self.index.get(tok)
            if i is not None:
                tf[i] = tf.get(i, 0) + 1
        x = {i: c * self.idf[i] for i, c in tf.items()}
        norm = math.sqrt(math.fsum(v * v for v in x.values())) or 1.0
        return [b + math.fsum(row[i] * v / norm for i, v in x.items()) for row, b in zip(self.coef, self.intercept)]

    def predict(self, text):
        """(intent, khoảng cách tới intent đứng thứ hai)."""
        s = self.scores(text)
        best = max(range(len(s)), key=lambda i: s[i])
        return self.classes[best], s[best] - max(v for i, v in enumerate(s) if i != best)

    def known(self, text):
        """Tỉ lệ từ của câu có trong vốn từ của mô hình."""
        toks = TOKEN.findall(text.lower())
        return sum(t in self.index for t in toks) / float(len(toks)) if toks else 0.0

    def restore(self, text):
        """Câu gõ không dấu → có dấu: chọn chuỗi từ hay gặp nhất trong dữ liệu (Viterbi trên cặp từ).
        Câu đã có dấu thì giữ nguyên."""
        text = nfc(text)
        if not text or has_accent(text):
            return text
        best = {'': (0.0, [])}
        for tok in re.findall(r'\w+|[^\w\s]+', text):
            step = {}
            for w in self.forms.get(tok) or [tok]:
                p = (self.uni.get(w, 0) + 0.5) / self.total
                score, path = max(((sc + math.log((self.bi.get('%s %s' % (prev, w), 0) + p) / (self.uni.get(prev, 0) + 1.0)), pa)
                                   for prev, (sc, pa) in best.items()), key=lambda x: x[0])
                step[w] = (score, path + [w])
            best = step
        return ' '.join(max(best.values(), key=lambda x: x[0])[1])


@lru_cache(maxsize=4)
def load(path=None):
    """Mô hình, hoặc None nếu thiếu / hỏng file (khi đó chỉ dùng luật + bộ so khớp từ khóa)."""
    try:
        with open(path or PATH, encoding='utf-8') as f:
            return IntentModel(json.load(f))
    except (OSError, ValueError, KeyError, TypeError) as e:
        print('[Giọng nói] Không nạp được mô hình intent, dùng bộ so khớp từ khóa:', e)
        return None
