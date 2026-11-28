"""Chuẩn hóa câu tiếng Việt."""
import re
import unicodedata

from . import numbers

_OLD_TONE = dict(zip('oà oá oả oã oạ oè oé oẻ oẽ oẹ uỳ uý uỷ uỹ uỵ'.split(),
                     'òa óa ỏa õa ọa òe óe ỏe õe ọe ùy úy ủy ũy ụy'.split()))
_OLD_TONE_RE = re.compile(r'(?<!q)(%s)(?!\w)' % '|'.join(_OLD_TONE))


def fold(text):
    """Chữ thường, bỏ dấu, đ → d, ký tự khác chữ/số → khoảng trắng. "Điều-hoà" → "dieu hoa"."""
    t = unicodedata.normalize('NFD', (text or '').lower())
    t = ''.join(ch for ch in t if unicodedata.category(ch) != 'Mn').replace('đ', 'd')
    return ' '.join(re.sub(r'[^\w]+', ' ', t).split())


def nfc(text):
    return ' '.join(unicodedata.normalize('NFC', text or '').lower().split())


def has_accent(text):
    return any(ch == 'đ' or unicodedata.category(ch) == 'Mn' for ch in unicodedata.normalize('NFD', text.lower()))


def tidy(text):
    """Dạng dùng cho luật: một kiểu bỏ dấu (hòa, hủy), số là chữ số, từ viết tắt được viết đủ."""
    t = nfc(text).replace('%', ' phần trăm ').replace('°', ' độ ')
    t = re.sub(r'[^\w:]+', ' ', t)
    t = re.sub(r'(?<!\d):|:(?!\d)', ' ', t)
    t = _OLD_TONE_RE.sub(lambda m: _OLD_TONE[m.group(1)], ' '.join(t.split()))
    for pat, to in ((r'\b(ti vi|tê vê|vô tuyến|television)\b', 'tivi'), (r'\b(đh|dh)\b', 'điều hòa'),
                    (r'\b(ko|hông|hok|khum)\b', 'không'), (r'\bhdmi(\d)\b', r'hdmi \1'), (r'\btỉ lệ\b', 'tỷ lệ'),
                    (r'\b(\d+) ?(p|ph)\b', r'\1 phút'), (r'\b(\d+) ?h(\d+)\b', r'\1 giờ \2 phút'),
                    (r'\b(\d+) ?h\b', r'\1 giờ'), (r'\b(\d+)(độ|phút|giờ|tiếng)\b', r'\1 \2')):
        t = re.sub(pat, to, t)
    t = numbers.to_digits(t)
    return re.sub(r'\bđộ (c|xê|celsius)\b', 'độ', t)
