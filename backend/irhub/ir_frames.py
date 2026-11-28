"""Chuẩn hóa một lần bấm remote trước khi đem đi so sánh / nhận dạng.

Mắt thu trả về toàn bộ những gì remote gửi trong một lần bấm, cho tới khi im lặng đủ lâu (IR_END_GAP_MS, mặc định
50 ms). Trong đó có thể có:
  - khung đầy đủ + các mã lặp ngắn (NEC khi giữ nút: 9000/2250/560)   → bỏ mã lặp, giữ khung
  - nhiều khung giống hệt nhau (Samsung, Sony gửi lặp)                → giữ 1 khung
  - nhiều khung KHÁC nhau (điều hòa 2–3 đoạn, cách nhau 10–40 ms)     → giữ cả cụm, kể cả khoảng lặng giữa các đoạn

Nhờ vậy ir_decode.decode() vẫn nhận đúng NEC/SAMSUNG/SONY/PANASONIC (bộ giải mã đòi khung không dư xung),
còn mã điều hòa không bị cắt vụn thành nhiều lần thu khác nhau.
"""

FRAME_GAP_US = 7000      # khoảng lặng dài hơn 7 ms = sang khung mới trong cùng một lần bấm
MIN_FRAME_LEN = 12       # khung ngắn hơn (mã lặp NEC, nhiễu) không dùng


def split_frames(raw, gap_us=FRAME_GAP_US):
    """Tách theo khoảng lặng dài. Trả (frames, gaps): gaps[i] là khoảng lặng ngay sau frames[i]."""
    frames, gaps, cur = [], [], []
    for i, v in enumerate(raw):
        if i % 2 == 1 and v >= gap_us:
            frames.append(cur)
            gaps.append(v)
            cur = []
        else:
            cur.append(v)
    if cur:
        frames.append(cur)
    return frames, gaps


def same_frame(a, b, tol=0.25, abs_us=150, len_slack=2):
    """Hai khung giống nhau: độ dài lệch tối đa len_slack, mỗi giá trị lệch ≤ 25 % hoặc ≤ 150 µs."""
    if abs(len(a) - len(b)) > len_slack:
        return False
    return all(abs(x - y) <= max(tol * max(x, y), abs_us) for x, y in zip(a, b))


def normalize(raw, gap_us=FRAME_GAP_US, min_len=MIN_FRAME_LEN):
    """Trả mảng xung đã chuẩn hóa (bắt đầu và kết thúc bằng mark), hoặc None nếu chỉ là nhiễu."""
    raw = [int(v) for v in raw if v > 0]
    if len(raw) % 2 == 0 and raw:
        raw = raw[:-1]                        # bỏ space thừa ở cuối
    frames, gaps = split_frames(raw, gap_us)
    full = [i for i, f in enumerate(frames) if len(f) >= min_len]
    if not full:
        return None
    first = frames[full[0]]
    if all(same_frame(first, frames[i]) for i in full[1:]):
        return list(first)                    # 1 khung, hoặc các khung lặp giống nhau
    out = list(first)                         # điều hòa: ghép các khung đầy đủ, giữ khoảng lặng ngay trước mỗi khung
    for prev, i in zip(full, full[1:]):
        out += [gaps[i - 1]] + frames[i]
    return out


def repeat_plan(raw, protocol=None):
    """Số lần phát lặp và khoảng lặng khi phát tại Pi. Sony cần nhận mã ít nhất 3 lần, chu kỳ 45 ms."""
    if protocol == 'SONY':
        return 3, max(10000, 45000 - sum(raw))
    return 1, 0
