"""Số đọc bằng chữ → chữ số: "hai lăm" → 25, "một trăm hai mươi" → 120.

Từ đơn ("một", "ba", "năm") chỉ là số khi đứng cạnh đơn vị, để không phá "một chút", "ba mẹ".
"""
D = {'một': 1, 'hai': 2, 'ba': 3, 'bốn': 4, 'năm': 5, 'sáu': 6, 'bảy': 7, 'bẩy': 7, 'tám': 8, 'chín': 9}
LAST = dict(D, **{'mốt': 1, 'tư': 4, 'lăm': 5, 'nhăm': 5})
ONLY_LAST = ('mốt', 'tư', 'lăm', 'nhăm')
UNIT = ('độ', 'phút', 'giờ', 'tiếng', 'giây', 'phần', 'nấc', 'kênh')
BEFORE = ('kênh', 'số', 'hdmi', 'mức')


def _read(w, i):
    """(giá trị, số từ đã đọc) hoặc None."""
    at = lambda k: w[i + k] if i + k < len(w) else ''  # noqa: E731
    a, b, c = at(0), at(1), at(2)
    if a == 'mười':
        return (10 + LAST[b], 2) if b in LAST and b not in ('mốt', 'tư') else (10, 1)
    if a in ('hăm', 'băm') and b in LAST:       # "hăm ba" = 23
        return (20 if a == 'hăm' else 30) + LAST[b], 2
    if a not in D:
        return None
    n = D[a]
    if b == 'trăm':
        if c in ('linh', 'lẻ') and at(3) in LAST:
            return n * 100 + LAST[at(3)], 4
        if c == 'mười' or (c in D and at(3) == 'mươi'):
            rest, used = _read(w, i + 2)
            return n * 100 + rest, 2 + used
        return n * 100, 2
    if b == 'mươi' or b == 'chục':
        return (n * 10 + LAST[c], 3) if c in LAST else (n * 10, 2)
    if n >= 2 and b in ONLY_LAST:
        return n * 10 + LAST[b], 2
    if n <= 3 and b in D and c == 'độ' and (a, b) != ('một', 'hai'):
        return n * 10 + D[b], 2                 # "hai sáu độ" = 26
    if b in UNIT or (i and w[i - 1] in BEFORE):
        return n, 1
    return None


def to_digits(text):
    w, out, i = text.split(), [], 0
    while i < len(w):
        got = _read(w, i)
        if got:
            out.append(str(got[0]))
            i += got[1]
        else:
            out.append(w[i])
            i += 1
    return ' '.join(out)
