"""Luật nghĩa, chốt an toàn và bóc thông số cho câu lệnh. Không đụng CSDL, không phát IR.

analyse(text) → Meaning: intent (từ chốt an toàn, luật nghĩa, hoặc mô hình) + độ chắc chắn.
action(m)     → thao tác {action, value|step…}, hoặc {msg} khi hiểu nhưng không làm được, hoặc None khi chưa rõ.

Nguyên tắc: phát nhầm (bật/tắt điều hòa thật) tệ hơn hỏi lại. Vì vậy intent nào của mô hình cũng phải có
từ làm bằng chứng trong câu, và câu hỏi / phủ định / kể lại / có thời gian không bao giờ thành phát ngay.
"""
import re

from . import textnorm

MIN_MARGIN = 0.25       # mô hình hơn intent đứng thứ hai ít nhất ngần này mới coi là chắc chắn
MIN_KNOWN = 0.6         # câu không nhắc thiết bị: ít nhất 60 % số từ phải nằm trong vốn từ
REL_MAX = 10            # tăng/giảm âm lượng một câu tối đa ngần này nấc
REL_VOLUME = 3
TIMER_MAX_MIN = 24 * 60

TYPE_PAT = {'ac': r'\b(máy điều hòa|điều hòa|máy lạnh)\b', 'tv': r'\b(tivi|tv)\b',
            'projector': r'\b(máy chiếu|projector)\b', 'light': r'\b(bóng đèn|đèn)\b'}
UNIT = r'(độ|phút|giờ|tiếng|giây|phần|nấc|kênh)'

# Tên nơi chốn: có trong câu mà nhà không có phòng đó → không phát sang phòng khác.
PLACES = sorted((
    'phòng khách', 'phòng ngủ', 'phòng họp', 'phòng giải trí', 'phòng ngủ con', 'phòng ngủ chính', 'phòng ăn',
    'phòng học', 'phòng karaoke', 'phòng làm việc', 'phòng bếp', 'phòng chờ', 'phòng đào tạo', 'phòng chiếu phim',
    'phòng hội thảo', 'lớp học', 'cầu thang', 'nhà vệ sinh', 'sân vườn', 'hành lang', 'sảnh', 'phòng tắm',
    'phòng thờ', 'lối vào', 'gara', 'ban công', 'nhà bếp', 'phòng vệ sinh', 'phòng sách', 'phòng game', 'phòng gym',
    'phòng bé', 'phòng trẻ em', 'phòng bố mẹ', 'phòng ông bà', 'phòng kho', 'nhà kho', 'văn phòng', 'hội trường',
    'phòng giám đốc', 'phòng máy', 'phòng ngủ phụ', 'phòng ngủ lớn', 'phòng ngủ nhỏ'), key=len, reverse=True)
PLACE_RE = re.compile(r'\b(phòng ngủ [1-9](?! %s)|phòng số \d+|phòng [1-9](?! %s)|tầng \d+|lầu \d+|tầng (trên|dưới)'
                      r'|phòng bên|hàng xóm|nhà (mẹ|bố|ba|má|ông|bà|cô|chú|cậu|anh|chị|em|bạn|ngoại|nội|bên|khác)|%s)\b'
                      % (UNIT, UNIT, '|'.join(PLACES)))

ON = re.compile(r'\b(bật|mở|khởi động|kích hoạt|khởi chạy|chạy|hoạt động)\b')
ON_STRICT = re.compile(r'\b(bật|mở|khởi động|kích hoạt)\b')
OFF = re.compile(r'\b(tắt|ngắt|cắt|ngưng|ngừng|dừng|nghỉ|off)\b')
# Có các từ này thì "bật/tắt" là bật/tắt một tính năng, không phải nguồn thiết bị.
NOT_POWER = re.compile(
    r'\b(đảo|cánh|swing|hướng|timer|hẹn|tự động|hình|tiếng|âm|loa|mute|im lặng|chế độ|độ|ẩm|sáng|màu|menu|kênh'
    r'|ứng dụng|app|hdmi|usb|vga|cổng|đầu vào|ngõ vào|nguồn vào|input|đóng băng|freeze|blank|video|nhạc|bài|nút|phát'
    r'|pause|play|stop|tua|gió|quạt|to|nhỏ|máy tính|laptop|pc|cài đặt|thông tin|phụ đề|đèn|cửa|rèm|wifi|bluetooth|nước|khóa|turbo|eco)\b')
STOP_MEDIA = re.compile(r'\b(dừng|ngừng|ngưng)\b.*\b(phim|nhạc|video|bài)\b')
FILLER = frozenset(
    'nguồn lại lên đi thôi giúp giùm dùm hộ tôi mình em anh chị bạn ơi hãy vui lòng làm ơn nhờ phiền xin này nè ê trợ lý '
    'nhé nha với ạ ngay luôn nhanh cái chiếc con cho ở trong tại hẳn của nào cả hết tất các toàn bộ mọi xem '
    'máy thì được ok oke okay ừ ừm alo dạ vâng lập tức liền phòng nó đấy đó kia ấy dậy đê coi chứ cháu bố mẹ ông bà cô chú cậu'.split())
# Cả cụm mới là từ đệm (từng từ lẻ thì không)
FILLER_PHRASE = re.compile(r'\b(cho (mát|ấm)|(lạnh|nóng|oi|rét) quá|(ngắt|cắt) điện|để xem|xem (phim|thử)|lên xem|trong nhà|cả nhà|giúp việc|bây giờ|thiết bị|càng sớm càng tốt)\b')
VERB_WORDS = frozenset('bật mở khởi động kích hoạt chạy tắt ngắt cắt ngưng ngừng dừng nghỉ off'.split())
# Danh sách cho phép: câu ra lệnh chỉ được gồm từ đệm + từ của đúng thao tác đó. Thừa một từ lạ là hỏi lại,
# nhờ vậy "mua điều hòa 18 triệu", "điều hòa giảm giá", "con mèo làm tắt điều hòa" không thành lệnh.
COMMON = ('đặt chỉnh để cài thiết lập đổi chuyển sang qua thành về mức là vào chọn điều chút một tí tý xíu nữa xuống hơn quá '
          'hơi trên số')
WORDS = {k: frozenset((COMMON + ' ' + v).split()) for k, v in {
    'temp': 'độ nhiệt giảm tăng hạ nâng bớt thêm lạnh mát ấm nóng oi rét còn tới đến khoảng tầm c gió mạnh nhẹ vừa sâu',
    'fan': 'gió tốc độ quạt mạnh mẽ nhẹ nhỏ yếu thấp cao lớn to vừa trung bình tối thiểu đa tự động auto max min thổi '
           'tăng giảm hạ nâng bớt thêm chậm nhất',
    'mode': 'chế độ lạnh mát sưởi ấm nóng hút khử ẩm quạt gió khô thông chỉ kích cool heat dry fan',
    'volume': 'âm lượng thanh phần trăm tiếng loa volume giảm tăng hạ nâng bớt thêm to nhỏ bé lớn ồn vặn nấc còn tới đến',
    'timer': 'sau hẹn giờ tiếng phút rưỡi nửa tự động timer ngủ sleep đồng hồ trong vòng khoảng',
    'channel': 'kênh trước tiếp theo sau quay kế tăng lùi cũ trở vừa giảm khác next prev previous đến tới truyền hình',
    'input': 'cổng hdmi vga usb truyền hình cáp đầu input ăng ten antenna tín hiệu ngõ bấm nút',
    'mute': 'tiếng âm thanh loa lượng im lặng mute unmute có chế độ tạm bỏ hủy trở câm thoát',
    'freeze': 'hình ảnh đóng băng cố định giữ yên nguyên khóa khung freeze unfreeze hủy bỏ chế độ màn tiếp tục',
    'blank': 'hình ảnh tạm thời màn đen ẩn chiếu hiện blank xóa khôi phục che',
    'swing': 'gió đảo cánh hướng chiều thổi swing xoay quay ngang dọc trái phải dưới đứng yên cố định quạt chế độ tự động',
    'key': 'nút bấm nhấn phím mũi tên di trái phải dưới ok xác nhận mục lựa thoát khỏi quay trở back màn hình chính trang '
           'chủ home menu enter tín hiệu cổng đầu input ngõ',
    'button': 'nút bấm nhấn phím menu thông tin info settings phát tạm tiếp tục tiếp theo trước bài phim video nhạc tua '
              'tới nhanh pause play stop next previous hình ảnh màn lấy nét độ tỷ lệ khung keystone zoom phóng thu nhỏ to '
              'méo sửa lật ngược xoay dịch focus vuông vức rõ chiếu hiển thị chính',
}.items()}
# Sau chữ "phòng" mà là từ khác các từ này thì coi là tên một phòng lạ ("phòng sếp")
AFTER_ROOM = frozenset(w for v in WORDS.values() for w in v) | FILLER | VERB_WORDS | frozenset(
    'điều máy tivi tv projector đèn đang còn thì và rồi bí ngột'.split())
AFTER_ROOM -= frozenset('mẹ bố cháu cô chú cậu ông bà anh chị em con nó kia ấy khác'.split())
EVERY = re.compile(r'\b(hết|tất cả|toàn bộ|mọi)\b')
RUN = re.compile(r'\bcho\b.*\b(chạy|hoạt động)\b|\b(chạy|khởi chạy) (lại )?(cái )?(máy|điều hòa|tivi|tv|projector)\b')
ALL = re.compile(r'\b(tất cả|toàn bộ|hết|mọi|các)\b')

# ---------- chốt an toàn ----------
BUT_KEEP_POWER = re.compile(r'\b(nhưng|mà) (đừng|không|vẫn|đừng có) (tắt|bật)( nguồn)?( máy chiếu| máy)?\b')
ABOUT_TIMER = r'(hẹn giờ|hẹn (tắt|bật|mở)|timer|(tự động|tự) (tắt|bật|mở|ngắt)|lịch (tắt|bật))'
CANCEL = re.compile(r'\b(hủy|xóa|bỏ|gỡ|dừng|ngừng|ngưng|thôi|không|đừng|khỏi)\b.*\b%s\b'
                    r'|\btắt( chế độ)?( cái)? (hẹn giờ|timer)\b|\b(hủy|xóa|bỏ)( cái)? hẹn$|\b(hẹn giờ|timer)\b.*\b(hủy|xóa)\b' % ABOUT_TIMER)
CANCEL_STRONG = re.compile(r'\b(hủy|xóa|bỏ|gỡ|không|đừng|khỏi)\b')
DONT = re.compile(r'\b(đừng|chớ|cấm|khỏi (cần|phải|bật|tắt|mở)|không (cần|muốn|được|nên|cho phép)|chưa (cần|muốn|được))\b')
NOT_VERB = re.compile(r'\bkhông (\w+ )?(bật|tắt|mở|ngắt|tăng|giảm|hạ|chỉnh|đổi|chuyển|khởi động|đặt|chạy|hẹn)\b'
                      r'|\bdừng (có |nên |tự )?(bật|tắt|mở|ngắt|tăng|giảm|hạ|chỉnh)\b')     # Vosk nghe "đừng" thành "dừng"
CAN_YOU = re.compile(r'\b(có )?được (không|chứ)\b')
TAIL = re.compile(r'( (giúp|giùm|dùm|hộ)( (tôi|mình|em|anh|chị|với))?| nhé( bạn)?| nha| với| ạ| bạn| vậy| thế| nhỉ| nào(?<!chế độ nào)(?<!nguồn nào)(?<!kênh nào)(?<!thế nào))$')
QUESTION = re.compile(
    r'\b(bao nhiêu|bao lâu|mấy (độ|nấc)|là gì|liệu|đang (là )?\d+|kênh (mấy|nào)|nguồn (nào|gì)|chế độ (nào|gì)|mức nào|thế nào|ra sao|trạng thái|tình trạng'
    r'|kiểm tra|hay (là )?(tắt|bật|mở|đang|không|chưa)|đang (chạy|bật|mở|tắt|hoạt động|để|ở|dùng|phát)'
    r'|có (đang|bật|mở|tắt|chạy|hoạt động|phải)|cho( tôi| mình| em)? (hỏi|biết)|xin hỏi|tại sao|vì sao|làm sao'
    r'|bao giờ|ai (bật|tắt|mở|đã)|sao (lại|mà))\b|^sao\b|\bsao\b.*\blại (tắt|bật)\b|\b(chưa|không|à|hả|sao|chăng)$')
TOLD = re.compile(r'\b(đã|vừa|mới|lỡ|bị|tự nhiên|hôm qua) (được |mới )?(bật|tắt|mở|ngắt)\b'
                  r'|\b(bật|tắt|mở|ngắt) (rồi|mất rồi|xong)$|\bhôm qua\b')
LATER = re.compile(
    r'\bnếu\b|\bkhi (nào|tôi|mình|có|trời|nhiệt|đi|về)\b|\b(sau|trước) khi\b|\bmỗi (ngày|tối|sáng|đêm|khi)\b'
    r'|\b(hằng|hàng) (ngày|tối|đêm)\b|\bngày mai\b|\b(sáng|tối|trưa|chiều|đêm) (mai|nay)\b|\blúc (\d+|nửa|giữa|trưa|tối|sáng|khuya)\b|\bnửa đêm\b'
    r'|\b\d+ giờ (sáng|trưa|chiều|tối|đêm|kém)\b|\b\d{1,2}:\d\d\b(?<!16:10)|\bđến sáng\b|\b(lát|chốc) nữa\b'
    r'|\b(tí|chút) nữa (thì|hãy|mới)\b')
HOURS = r'(\d+) (?:giờ|tiếng)(?: đồng hồ)?'
DURATIONS = (
    (re.compile(r'\b%s rưỡi\b' % HOURS), lambda m: int(m.group(1)) * 60 + 30),
    (re.compile(r'\b%s (\d+) phút\b' % HOURS), lambda m: int(m.group(1)) * 60 + int(m.group(2))),
    (re.compile(r'\bnửa (tiếng|giờ)\b'), lambda m: 30),
    (re.compile(r'\b%s\b(?! (mạnh|vừa|nhẹ|tự động|cao|thấp|to|lớn|nhỏ|mức|\d))' % HOURS), lambda m: int(m.group(1)) * 60),
    (re.compile(r'\b(\d+) phút\b'), lambda m: int(m.group(1))),
)
TIMER_MARK = re.compile(r'\b(sau|nữa|hẹn|timer|tự động|tự|rồi|trong vòng|sleep|ngủ)\b|\btrong (\d+|nửa)')

# ---------- luật nghĩa ----------
SWING = re.compile(r'\b(đảo (gió|cánh|chiều)|cánh (đảo|gió)|swing|hướng gió|xoay (quạt|gió|cánh)|đảo$|thổi ngang)\b'
                   r'|\bgió\b.*\bthổi (lên|xuống)\b')
COOLER = re.compile(r'\btăng (độ )?(lạnh|mát)\b|\b(lạnh|mát) (hơn|thêm)\b|\bbớt nóng\b|\blàm (mát|lạnh)\b.*\bhơn\b')
WARMER = re.compile(r'\b(ấm|nóng) (hơn|lên|thêm)\b|\bbớt (lạnh|mát)\b|\bgiảm (độ )?(lạnh|mát)\b')
TOO_HOT = re.compile(r'\b(nóng|oi) (quá|thế|vậy)\b')
TOO_COLD = re.compile(r'\b(lạnh|rét) (quá|thế|vậy)\b')
CHATTER = re.compile(r'\b(trời|thời tiết|ngoài|nước|cơm|canh|cà phê|tủ lạnh|hôm nay|người|sốt|bia|trà)\b')
COMMAND_VERB = re.compile(r'\b(đặt|chỉnh|để|cho|cài|thiết lập|tăng|giảm|hạ|nâng|bớt|thêm|bật|mở|chuyển|đổi|lên|xuống|về)\b')
HUMIDITY = re.compile(r'\bđộ ẩm\b|(?<!hút )(?<!khử )\bẩm (hơn|lên|thêm)\b')
BRIGHT = re.compile(r'\bđộ sáng\b|\bsáng (hơn|lên|\d+)\b|\btối (hơn|đi|lại|bớt)\b|\bchói\b|\bmờ quá\b')
VOLUME = re.compile(r'\b(âm lượng|âm thanh|tiếng|loa|volume|âm)\b|\b(to|lớn|nhỏ|bé) (lên|hơn|lại|quá|bớt|đi)\b|\bồn\b|\b(mở|vặn) to\b|\bto tiếng\b')
LOUDER = re.compile(r'\b(mở|vặn) to\b|\bto (tiếng )?(hơn|lên)\b')
TEMP = re.compile(r'\b(nhiệt|nhiệt độ|lạnh|mát|nóng|ấm|rét)\b|\bđộ\b(?! (sáng|ẩm|phân giải|nét))')
FAN_WORD = re.compile(r'\b(gió|quạt|tốc độ|thổi|mạnh (lên|hơn))\b')
QUIETER = re.compile(r'\bvặn (nhỏ|bé)\b|\b(nhỏ|bé) tiếng (lại|hơn|đi|bớt|xuống)\b')
CHANNEL_PREV = re.compile(r'\b(trước|lùi|xuống|giảm|cũ|vừa xem|previous|prev)\b')
CHANNEL_NEXT = re.compile(r'\b(tiếp|kế|sau|lên|tăng|next|khác)\b|^(\w+ ){0,3}(đổi|chuyển) (\w+ )?kênh\b|\b(đổi|chuyển) kênh\b')
UNMUTE = re.compile(r'\bunmute\b|\b(bỏ|tắt|hủy|thoát) (chế độ )?(mute|im lặng|tắt tiếng|tắt âm)\b'
                    r'|\b(bật|mở)( lại)? (tiếng|âm thanh|loa|âm)\b(?! lượng)|\bcó (tiếng|âm thanh)\b')
MUTE = re.compile(r'\b(mute|im lặng|im)\b|\b(tắt|ngắt)( tạm)? (tiếng|âm|âm thanh|loa)\b|\bcâm\b')
FREEZE = re.compile(r'\b(đóng băng|dừng( khung)? hình|freeze|chạy lại|tiếp tục)\b|\b(giữ|khóa|cố định|ngừng)\b.*\bhình\b')
UNFREEZE = re.compile(r'\b(bỏ|hủy|tắt|thôi|mở khóa|chạy lại|tiếp tục|unfreeze)\b')
BLANK = re.compile(r'\b(hình|màn hình đen|blank)\b')
BLANK_HIDE = re.compile(r'\b(tắt|ẩn|xóa|ngưng|ngừng|đen|blank|che)\b')
BLANK_SHOW = re.compile(r'\b(hiện|bật|mở|khôi phục)\b')
APPS = re.compile(r'\b(ứng dụng|app|youtube|netflix|spotify|tiktok|fpt play|vtv go|zing|disney|vieon|facebook|prime|trình duyệt)\b')

MSG = {
    'negated': 'Câu có ý phủ định nên không phát lệnh nào.',
    'told': 'Câu giống kể lại hơn là ra lệnh nên không phát. Muốn điều khiển, hãy nói “bật …” hoặc “tắt …”.',
    'later': 'Chưa hỗ trợ hẹn theo giờ đồng hồ hay theo điều kiện nên không phát. Ví dụ: “tắt điều hòa sau 30 phút”.',
    'seconds': 'Hẹn giờ tính bằng phút. Ví dụ: “tắt điều hòa sau 1 phút”.',
    'timer_len': 'Muốn hẹn sau bao lâu? Ví dụ: “tắt điều hòa sau 30 phút”.',
    'timer_unsure': 'Chưa chắc bạn muốn hẹn giờ nên không hẹn. Hãy nói gọn: “tắt điều hòa sau 30 phút”.',
    'timer_range': 'Chỉ hẹn được từ 1 phút đến 24 giờ.',
    'timer_power': 'Hẹn giờ chỉ dùng để bật hoặc tắt, mỗi câu một việc. Ví dụ: “tắt điều hòa sau 30 phút”.',
    'multi': 'Mỗi câu chỉ một lệnh, hãy nói tách ra.',
    'humidity': 'Chưa điều khiển được độ ẩm. Có thể nói “điều hòa chế độ hút ẩm”.',
    'bright': 'Chưa điều khiển được độ sáng.',
    'light': 'Chưa điều khiển được đèn. Đèn có điều khiển IR thì thêm ở “Thêm thiết bị” rồi học nút.',
    'temp_range': 'Điều hòa chỉ đặt được từ 16 đến 30°C.',
    'mode': 'Chế độ này chưa hỗ trợ. Điều hòa có: làm mát, sưởi, hút ẩm, quạt.',
    'mode_type': 'Chưa hỗ trợ đổi chế độ cho thiết bị này. Có thể học một nút riêng cho chế độ đó.',
    'input': 'Nguồn vào này chưa hỗ trợ. Có thể học một nút riêng cho nguồn đó.',
    'hdmi': 'HDMI 1 hay HDMI 2? Hãy nói rõ, ví dụ “chuyển tivi sang HDMI 1”.',
    'button': 'Chưa có nút cho việc này. Học nút với tên đúng như cách bạn nói ở trang Thêm thiết bị.',
}


class Meaning:
    def __init__(self, text):
        self.text = text            # câu gốc đã thêm dấu
        self.full = ''              # câu đã chuẩn hóa
        self.s = ''                 # bỏ vế phụ "nhưng đừng tắt máy"
        self.body = ''              # bỏ thêm tên phòng và tên thiết bị bằng số
        self.intent = None
        self.by = None              # an toàn | luật | mô hình
        self.sure = False
        self.margin = 0.0
        self.msg = None
        self.types = set()
        self.names = []             # tên thiết bị có trong câu
        self.unknown_room = None
        self.minutes = None
        self.power = None

    def set(self, intent, by, msg=None):
        self.intent, self.by, self.sure, self.msg = intent, by, True, msg
        return self


def _without(text, phrase):
    """Bỏ một cụm khỏi câu, so không phân biệt dấu."""
    w, p = text.split(), textnorm.fold(phrase).split()
    f = [textnorm.fold(x) for x in w]
    for i in range(len(w) - len(p) + 1):
        if p and f[i:i + len(p)] == p:
            return ' '.join(w[:i] + w[i + len(p):])
    return text


_BASIC = dict(zip(
    'bat tat mo dieu hoa may lanh chua khong roi dao do che hen phut gio tieng huy phong khach ngu hop chieu tang giam kenh co dang am luong hinh nhiet manh nhe vua'.split(),
    'bật tắt mở điều hòa máy lạnh chưa không rồi đảo độ chế hẹn phút giờ tiếng hủy phòng khách ngủ họp chiếu tăng giảm kênh có đang âm lượng hình nhiệt mạnh nhẹ vừa'.split()))


def _basic_accents(text):
    """Dự phòng khi thiếu file mô hình: thêm dấu cho các từ khóa để chốt an toàn vẫn chạy."""
    t = textnorm.nfc(text)
    if textnorm.has_accent(t):
        return t
    t = re.sub(r'\btat ca\b', 'tất cả', t)
    return ' '.join(_BASIC.get(w, w) for w in t.split())


def numbers_in(text):
    """Các số có thể là thông số (bỏ số của cổng HDMI)."""
    return [int(n) for n in re.findall(r'(?<![\w:])(\d{1,4})(?![\w:])', re.sub(r'\bhdmi \d\b', ' ', text))]


def analyse(text, model=None, rooms=(), devices=(), predict=True):
    """Đọc nghĩa của câu. rooms = tên phòng có thật; devices = [(tên, loại)] của các thiết bị có thật."""
    m = Meaning(model.restore(text) if model else _basic_accents(text))
    m.full = s = textnorm.tidy(m.text)
    m.types = {t for t, pat in TYPE_PAT.items() if re.search(pat, s)}
    if 'hình' in s:
        s = ' '.join(BUT_KEEP_POWER.sub(' ', s).split())
    m.s = s

    body, plain = s, ' %s ' % textnorm.fold(s)
    real = [' %s ' % textnorm.fold(textnorm.tidy(r)) for r in rooms]
    here = [r for r in real if r.strip() and r in plain]         # phòng có thật được nói tới
    for found in PLACE_RE.finditer(s):
        if not any(' %s ' % textnorm.fold(found.group(0)) in r for r in here):
            m.unknown_room = found.group(0)
            break
    for name, kind in devices:
        words = [textnorm.tidy(name)] + (textnorm.tidy(name).split()[:1] if kind == 'other' else [])
        for w in words:
            if w and not w.isdigit() and ' %s ' % textnorm.fold(w) in plain:
                m.names.append(w)
                if kind in TYPE_PAT:
                    m.types.add(kind)
    for r in sorted(rooms, key=len, reverse=True):
        body = _without(body, textnorm.tidy(r))
    body = ' '.join(PLACE_RE.sub(' ', body).split())
    if not m.unknown_room:
        for hit in re.finditer(r'\bphòng (\w+)', body):
            next_word = hit.group(1)
            if next_word not in AFTER_ROOM and not next_word.isdigit():
                m.unknown_room = hit.group(0)
                break
    for name in (n.strip() for n, _ in devices if n.strip().isdigit()):
        body = re.sub(r'(\b(?:điều hòa|máy lạnh|tivi|máy chiếu|thiết bị|máy)|^(?:bật|tắt|mở)) %s\b(?! %s)'
                      % (re.escape(name), UNIT), r'\1', body)
    m.body = ' '.join(body.split())

    if _guard(m):
        return m

    coverage = 0.0
    if model and predict:
        sent = textnorm.nfc(m.text)
        m.intent, m.margin = model.predict(sent)
        m.by, coverage = 'mô hình', model.known(sent)
        m.sure = m.margin >= MIN_MARGIN and coverage > 0
        if not m.types and (len(sent.split()) < 2 or coverage < MIN_KNOWN or CHATTER.search(m.body)):
            m.sure = False
    rule = _meaning_rule(m)
    if rule:
        m.set(rule, 'luật')
    return m


def _guard(m):
    s, b = m.s, m.body
    if CAN_YOU.search(s):                   # "bật tivi được không" là nhờ, không phải hỏi
        s = ' '.join(CAN_YOU.sub(' ', s).split())
        b = ' '.join(CAN_YOU.sub(' ', b).split())
    minutes = next((fn(hit) for pat, fn in DURATIONS for hit in [pat.search(b)] if hit), None)

    if CANCEL.search(b) and (minutes is None or CANCEL_STRONG.search(b)):
        return m.set('CANCEL_TIMER', 'an toàn')
    if DONT.search(s):
        return m.set('NEGATED', 'an toàn', MSG['negated'])
    q = s
    while TAIL.search(q):
        q = TAIL.sub('', q)
    if QUESTION.search(q):
        return m.set('CHECK_STATUS', 'an toàn')
    if NOT_VERB.search(s):
        return m.set('NEGATED', 'an toàn', MSG['negated'])
    if TOLD.search(q):
        return m.set('STATEMENT', 'an toàn', MSG['told'])
    if LATER.search(b):
        return m.set('LATER', 'an toàn', MSG['later'])
    if re.search(r'\b\d+ giây\b', b):
        return m.set('SET_TIMER', 'an toàn', MSG['seconds'])
    if minutes is None:
        if re.search(r'\b(hẹn giờ|hẹn (tắt|bật|mở)|timer)\b|\b(tự động|tự) (tắt|bật|mở|ngắt)\b', b):
            return m.set('SET_TIMER', 'an toàn', MSG['timer_len'])
        return None
    if re.search(r'\b(hẹn gặp|hẹn lại)\b', b) or not TIMER_MARK.search(b):
        return m.set('SET_TIMER', 'an toàn', MSG['timer_len'])
    if not 1 <= minutes <= TIMER_MAX_MIN:
        return m.set('SET_TIMER', 'an toàn', MSG['timer_range'])
    on, off = bool(ON_STRICT.search(b) or RUN.search(b)), bool(OFF.search(b))
    if not (on or off or re.search(r'\b(hẹn giờ|hẹn|timer|sleep|tự động|ngủ)\b', b)):
        return m.set('SET_TIMER', 'an toàn', MSG['timer_power'])        # "sau 2 tiếng điều hòa vẫn chưa mát"
    other = re.search(r'\b\d+ độ\b|\bkênh\b|\bâm lượng\b|\bchế độ (?!hẹn|ngủ)', b)
    if other or (on and off):
        return m.set('SET_TIMER', 'an toàn', MSG['timer_power'])
    if stray(m, 'timer'):
        return m.set('SET_TIMER', 'an toàn', MSG['timer_unsure'])
    m.minutes, m.power = minutes, 'on' if on else 'off'      # "hẹn giờ ngủ 30 phút" = tắt sau 30 phút
    return m.set('SET_TIMER', 'an toàn')


def _meaning_rule(m):
    b, types = m.body, m.types
    if SWING.search(b) and not types & {'tv', 'projector', 'light'}:
        return 'SET_SWING'
    if 'light' in types:
        return None
    if re.search(r'\bkênh\b', b) and 'danh sách' not in b and 'ac' not in types:
        if re.search(r'\bkênh( số)? \d+\b(?! kênh)|\bsố \d+\b', b):
            return 'SET_CHANNEL'
        if CHANNEL_PREV.search(b):
            return 'PREV_CHANNEL'
        if CHANNEL_NEXT.search(b):
            return 'NEXT_CHANNEL'
        return None
    if types & {'tv', 'projector'} and 'kênh' not in b:
        if UNMUTE.search(b):
            return 'UNMUTE'
        if MUTE.search(b):
            return 'MUTE'
        if LOUDER.search(b) and 'hình' not in b:
            return 'INCREASE_VALUE'
        if QUIETER.search(b) and 'hình' not in b:
            return 'DECREASE_VALUE'
        if 'projector' in types and re.search(r'\bdừng khung hình\b', b):
            return 'FREEZE_DISPLAY'
    if types - {'ac'} or HUMIDITY.search(b) or BRIGHT.search(b) or re.search(r'\b(âm lượng|phần trăm)\b', b):
        return _power_rule(m)

    if 'ac' in types and not OFF.search(b) and not HUMIDITY.search(b) and not re.search(r'\b(1[6-9]|2\d|30)\b', b):
        if re.search(r'\b(hút ẩm|khử ẩm)\b', b):
            return 'SET_MODE'
        rest = _without_devices(m)
        if re.search(r'\b(gió|thổi|tốc độ quạt|mạnh lên|mạnh hơn)\b', rest) and re.search(
                r'\b(mạnh|vừa|trung bình|nhẹ|yếu|tối đa|tối thiểu|số [123]|mức [123])\b', rest):
            return 'SET_FAN_SPEED'
    nums = numbers_in(b)
    degree = re.findall(r'\b(\d+) độ\b', b)
    if len(nums) == 1 and 16 <= nums[0] <= 30 and (degree or 'ac' in types or 'nhiệt' in b):
        if 'ac' in types or (not CHATTER.search(b) and (COMMAND_VERB.search(b) or len(b.split()) <= 3)):
            if not (OFF.search(b) and not degree):
                return 'SET_VALUE' if not OFF.search(b) else None
    verb = ON_STRICT.search(b) or OFF.search(b)
    if not verb and (types or not CHATTER.search(b)) and not FAN_WORD.search(b):
        rest = _without_devices(m)          # "máy lạnh thêm 2 độ": "lạnh" là tên máy, không phải "lạnh thêm"
        if COOLER.search(rest):
            return 'DECREASE_VALUE'
        if WARMER.search(rest):
            return 'INCREASE_VALUE'
        if not nums:
            up = re.search(r'\b(tăng|nâng)\b', b)
            down = re.search(r'\b(giảm|hạ)\b', b)
            if TOO_HOT.search(b) and not up:
                return 'DECREASE_VALUE'
            if TOO_COLD.search(b) and not down:
                return 'INCREASE_VALUE'
    return _power_rule(m)


def _power_rule(m):
    """Câu chỉ gồm bật/tắt + thiết bị (+ từ đệm)."""
    if not m.types and not ALL.search(m.body):
        return None
    for want, intent in (('on', 'TURN_ON'), ('off', 'TURN_OFF')):
        if power_ok(m, want) and not extra_words(m):
            return intent
    return None


def _without_devices(m, names=()):
    b = m.body
    for n in names:
        b = _without(b, n)
    for pat in TYPE_PAT.values():
        b = re.sub(pat, ' ', b)
    return ' '.join(CAN_YOU.sub(' ', b).split())


def extra_words(m, names=()):
    """Các từ ngoài bật/tắt, tên thiết bị và từ đệm."""
    rest = _without_devices(m, list(names) + m.names)
    return [w for w in FILLER_PHRASE.sub(' ', rest).split() if w not in FILLER and w not in VERB_WORDS]


def stray(m, kind, names=()):
    """Các từ không thuộc thao tác kind."""
    ok = WORDS.get(kind)
    return [w for w in extra_words(m, names) if w not in ok and not w.isdigit() and ':' not in w] if ok else []


def power_ok(m, want, names=()):
    """Câu có đúng là lệnh bật (want='on') / tắt ('off') nguồn không."""
    b = re.sub(r'\btất cả\b', ' hết ', _without_devices(m, list(names) + m.names))
    if NOT_POWER.search(b) or STOP_MEDIA.search(b) or APPS.search(b):
        return False
    if want == 'on':
        if not ON_STRICT.search(b) and not RUN.search(m.body):      # "điều hòa chạy" là kể, "cho điều hòa chạy" mới là lệnh
            return False
        return bool(ON.search(b)) and not OFF.search(b)
    return bool(OFF.search(b)) and not ON_STRICT.search(b)


# ---------- bóc thông số ----------
def action(m):
    """Thao tác của câu. None = chưa đủ bằng chứng (để bộ so khớp từ khóa thử)."""
    if m.msg:
        return {'msg': m.msg}
    fn = _SLOTS.get(m.intent)
    a = fn(m) if fn and m.sure else None
    if a and 'action' in a and stray(m, a['action']):
        return None
    return a


def _power(m):
    want = 'on' if m.intent == 'TURN_ON' else 'off'
    if 'light' in m.types:
        return {'msg': MSG['light']}
    if not power_ok(m, want) or extra_words(m):     # bật/tắt máy thật: thừa một từ lạ là hỏi lại
        return None
    rest = _without_devices(m)
    return {'action': 'power', 'value': want, 'all': bool(ALL.search(rest)), 'every': bool(EVERY.search(rest))}


def _value(m):
    b = m.body
    if HUMIDITY.search(b):
        return {'msg': MSG['humidity']}
    if 'light' in m.types:
        return {'msg': MSG['light']}
    if BRIGHT.search(b):
        return {'msg': MSG['bright']}
    tv = bool(m.types & {'tv', 'projector'})
    if not tv and re.search(r'\bgió\b', b) and not re.search(r'\b(1[6-9]|2\d|30)\b', b):
        return _fan(m)
    if not tv and TEMP.search(b) and not re.search(r'\b(âm lượng|loa|volume)\b', b):
        return _temp(m)
    if not tv and 'ac' in m.types:
        return _temp(m)
    if VOLUME.search(b) and 'ac' not in m.types:
        return _volume(m)
    return None


def _temp(m):
    b, nums = m.body, numbers_in(m.body)
    if re.search(r'\bphần trăm\b', b):
        return None
    if len(nums) > 1:
        tagged = [int(n) for n in re.findall(r'\b(\d+) độ\b', b)]
        nums = tagged if len(tagged) == 1 else None
        if nums is None:
            return None
    on = bool(ON_STRICT.search(b))
    if nums and 16 <= nums[0] <= 30:
        return None if OFF.search(b) else {'action': 'temp', 'value': nums[0], 'power_on': True}
    rest = _without_devices(m)
    if COOLER.search(rest):
        sign = -1
    elif WARMER.search(rest):
        sign = 1
    elif re.search(r'\b(giảm|hạ|bớt)\b', b):
        sign = -1
    elif re.search(r'\b(tăng|nâng|thêm)\b', b):
        sign = 1
    elif TOO_HOT.search(b) or (nums and re.search(r'\bxuống\b', b)):
        sign = -1
    elif TOO_COLD.search(b):
        sign = 1
    else:
        return {'msg': MSG['temp_range']} if nums else None
    if nums and (nums[0] > 14 or not nums[0]):
        return {'msg': MSG['temp_range']}
    if OFF.search(b) or (not nums and (FAN_WORD.search(b) or re.search(r'\bchế độ\b', b))):
        return None
    return {'action': 'temp', 'step': sign * (nums[0] if nums else 1), 'power_on': on}


def _volume(m):
    b, nums = m.body, numbers_in(m.body)
    if len(nums) > 1:
        return None
    if nums:
        n = nums[0]
        if n > 100:
            return None
        relative = re.search(r'\b(tăng|nâng|giảm|hạ|bớt|thêm)\b', b) \
            and not re.search(r'\b(về|thành|còn|mức|tới|đến) %d\b' % n, b) \
            and (n <= REL_MAX or re.search(r'\b(thêm|bớt|đi) %d\b|\b%d nấc\b' % (n, n), b))
        if not relative:
            return {'action': 'volume', 'value': n}
    if re.search(r'\b(tăng|nâng)\b', b):
        sign = 1
    elif re.search(r'\b(giảm|hạ|bớt)\b', b):
        sign = -1
    elif QUIETER.search(b) or re.search(r'\bto quá\b|\bồn\b|\b(nhỏ|bé) (lại|hơn|đi|bớt|xuống)\b|\bxuống\b', b):
        sign = -1
    elif LOUDER.search(b) or re.search(r'\b(nhỏ|bé)( tiếng)? quá\b|\b(to|lớn) (lên|hơn|nữa|thêm)\b|\bthêm\b|\blên\b', b):
        sign = 1
    else:
        return None
    return {'action': 'volume', 'step': sign * (min(nums[0], REL_MAX) if nums else REL_VOLUME)}


def mode_of(text):
    """Chế độ điều hòa được nói tới: id, 'unknown' (chế độ khác), hoặc None (không nói chế độ)."""
    hit = re.search(r'\bchế độ\b(.*)', text)
    part = hit.group(1).strip() if hit else text
    if re.search(r'\b(làm lạnh nhanh|lạnh nhanh|turbo|eco|ngủ|tiết kiệm|tự làm sạch|tự động|auto|im lặng|yên tĩnh)\b', part):
        return 'unknown'
    for pat, mode in ((r'\b(hút ẩm|khử ẩm|làm khô|khô|dry)\b', 'dry'), (r'\b(sưởi|làm ấm|làm nóng|heat)\b', 'heat'),
                      (r'\b(quạt gió|chỉ quạt|thông gió|fan)\b', 'fan'), (r'\b(làm mát|làm lạnh|cool)\b', 'cool')):
        if re.search(pat, part):
            return mode
    if not hit:
        return None
    for word, mode in (('ấm', 'heat'), ('nóng', 'heat'), ('quạt', 'fan'), ('lạnh', 'cool'), ('mát', 'cool')):
        if re.search(r'^(sang |là |thành |qua )?%s\b' % word, part):
            return mode
    return 'unknown'


def _mode(m):
    if m.types & {'tv', 'projector'}:
        return {'msg': MSG['mode_type']} if 'chế độ' in m.body else None
    if 'light' in m.types:
        return {'msg': MSG['light']}
    mode = mode_of(_without_devices(m))
    if mode == 'unknown':
        return {'msg': MSG['mode']}
    if not mode or OFF.search(m.body):
        return None
    return {'action': 'mode', 'value': mode, 'power_on': True}


def _fan(m):
    b = _without_devices(m)
    if not FAN_WORD.search(b) or OFF.search(b):
        return None
    if re.search(r'\b(tự động|auto)\b', b):
        return {'action': 'fan', 'value': 'auto', 'power_on': True}
    if re.search(r'\b(nhỏ|yếu|nhẹ) (bớt|đi|lại|hơn|xuống)\b|\b(giảm|hạ|bớt)\b', b) and not re.search(r'\bmức\b', b):
        return {'action': 'fan', 'step': -1}
    if re.search(r'\b(mạnh|to|lớn) (hơn|lên|thêm)\b|\b(tăng|nâng)\b', b) and not re.search(r'\bmức\b', b):
        return {'action': 'fan', 'step': 1}
    hit = re.search(r'\b(gió|quạt|tốc độ|mức)( mức| số)? ([123])\b', b)
    if hit:
        return {'action': 'fan', 'value': hit.group(3), 'power_on': True}
    for pat, level in ((r'\b(mạnh|cao|lớn|to|tối đa|max|nhanh nhất)\b', '3'), (r'\b(vừa|trung bình)\b', '2'),
                       (r'\b(nhẹ|nhỏ|yếu|thấp|bé|chậm|min|tối thiểu)\b', '1')):
        if re.search(pat, b):
            return {'action': 'fan', 'value': level, 'power_on': True}
    return None


def _swing(m):
    return {'action': 'swing'} if SWING.search(m.body) else None


def _mute(m):
    if UNMUTE.search(m.body):
        return {'action': 'mute', 'value': False}
    return {'action': 'mute', 'value': True} if MUTE.search(m.body) else None


def _channel(m):
    b = m.body
    if 'kênh' not in b:
        return None
    if m.intent == 'SET_CHANNEL':
        hit = re.search(r'\bkênh( số)? (\d+)\b(?! kênh)|\bsố (\d+)\b', b)
        return {'action': 'channel', 'value': int(hit.group(2) or hit.group(3))} if hit else None
    if CHANNEL_PREV.search(b):
        return {'action': 'channel', 'step': -1}
    if CHANNEL_NEXT.search(b):
        return {'action': 'channel', 'step': 1}
    return None


def _input(m):
    b = m.body
    if not re.search(r'\b(hdmi|usb|vga|nguồn|đầu vào|ngõ vào|cổng|input|ăng ten|truyền hình|wifi|laptop|av)\b', b):
        return None
    hit = re.search(r'\bhdmi (\d)\b', b)
    if hit:
        return {'action': 'input', 'value': 'HDMI ' + hit.group(1)} if hit.group(1) in '12' else {'msg': MSG['input']}
    if 'hdmi' in b:
        return {'msg': MSG['hdmi']}
    for pat, name in ((r'\busb\b', 'USB'), (r'\bvga\b', 'VGA'), (r'\b(truyền hình|ăng ten|antenna)\b', 'TV')):
        if re.search(pat, b):
            return {'action': 'input', 'value': name}
    if re.search(r'\b(sang|qua|thành|cổng) \w+', _without_devices(m)):
        return {'msg': MSG['input']}
    if re.search(r'\b(chuyển|đổi|chọn|bấm)\b', b) and not (OFF.search(b) or ON_STRICT.search(b)):
        return {'action': 'key', 'value': 'source'}
    return None


def _navigate(m):
    b = _without_devices(m)
    if re.search(r'\b(thoát|quay lại|trở lại|trở về|back)\b', b):
        return {'action': 'key', 'value': 'back'}
    if re.search(r'\b(trang chủ|màn hình chính|home)\b', b):
        return {'action': 'key', 'value': 'home'}
    for pat, names in ((r'\bmenu\b', ('menu',)), (r'\b(thông tin|info)\b', ('thông tin', 'info')),
                       (r'\bcài đặt\b', ('cài đặt', 'settings'))):
        if re.search(pat, b):
            return {'action': 'button', 'names': names}
    if re.search(r'\b(danh sách|phụ đề)\b', b):
        return {'msg': MSG['button']}
    if re.search(r'\b(bấm|nhấn|di chuyển|chọn|sang|đi|qua|phím|nút|ok|xác nhận|mũi tên)\b', b):
        for pat, key in ((r'\b(ok|xác nhận|chọn mục|enter)\b', 'ok'), (r'\btrái\b', 'left'), (r'\bphải\b', 'right'),
                         (r'\blên\b', 'up'), (r'\bxuống\b', 'down')):
            if re.search(pat, b):
                return {'action': 'key', 'value': key}
    return None


def _freeze(m):
    if not FREEZE.search(m.body) or re.search(r'\b(phát|video|nhạc|bài)\b', m.body):
        return None
    return {'action': 'freeze', 'value': not UNFREEZE.search(m.body)}


def _blank(m):
    b = m.body
    if not BLANK.search(b) or m.types & {'tv', 'ac'}:
        return None
    if BLANK_HIDE.search(b):
        return {'action': 'blank', 'value': True}
    return {'action': 'blank', 'value': False} if BLANK_SHOW.search(b) else None


def _button(m):
    pat = {'OPEN_APP': APPS, 'SET_COLOR': re.compile(r'\b(màu|ánh sáng)\b'),
           'MEDIA_CONTROL': re.compile(r'\b(phát|dừng|tua|pause|play|stop|bài|phim|video)\b'),
           'ADJUST_DISPLAY': re.compile(r'\b(hình|keystone|zoom|nét|focus|tỷ lệ|khung|méo)\b')}[m.intent]
    if not pat.search(m.body):
        return None
    if m.intent == 'ADJUST_DISPLAY':
        return {'action': 'button', 'names': ('menu',)}             # chỉnh hình máy chiếu làm trong Menu của máy
    if m.intent == 'MEDIA_CONTROL':
        for rx, names in MEDIA:
            if re.search(rx, m.body):
                return {'action': 'button', 'names': names}
    return {'msg': MSG['light' if m.intent == 'SET_COLOR' else 'button']}


MEDIA = ((r'\btua (lại|lui|ngược)\b', ('tua lại', 'rewind')), (r'\btua\b', ('tua nhanh', 'tua tới', 'forward')),
         (r'\b(tiếp theo|kế tiếp|next)\b', ('bài tiếp', 'tiếp theo', 'next')),
         (r'\b(trước|previous)\b', ('bài trước', 'previous')),
         (r'\b(tạm dừng|pause)\b', ('tạm dừng', 'pause', 'phát tạm dừng', 'play pause')),
         (r'\b(dừng|stop)\b', ('dừng phát', 'dừng', 'stop')),
         (r'\b(phát|play|tiếp tục)\b', ('phát', 'play', 'phát tạm dừng', 'play pause')))

_SLOTS = {
    'TURN_ON': _power, 'TURN_OFF': _power,
    'SET_VALUE': _value, 'INCREASE_VALUE': _value, 'DECREASE_VALUE': _value,
    'SET_MODE': _mode, 'SET_FAN_SPEED': _fan, 'SET_SWING': _swing,
    'MUTE': _mute, 'UNMUTE': _mute,
    'SET_CHANNEL': _channel, 'NEXT_CHANNEL': _channel, 'PREV_CHANNEL': _channel,
    'SET_INPUT': _input, 'NAVIGATE': _navigate, 'FREEZE_DISPLAY': _freeze, 'BLANK_SCREEN': _blank,
    'OPEN_APP': _button, 'MEDIA_CONTROL': _button, 'ADJUST_DISPLAY': _button, 'SET_COLOR': _button,
    'SET_TIMER': lambda m: {'action': 'timer', 'value': m.power, 'minutes': m.minutes} if m.minutes else None,
    'CANCEL_TIMER': lambda m: {'action': 'cancel_timer'} if m.by == 'an toàn' else None,
    'CHECK_STATUS': lambda m: {'action': 'status'},
}


def allowed(m, act, names=()):
    """Kiểm tra lại kết quả của bộ so khớp từ khóa trước khi cho phát."""
    a, b = act['action'], m.body
    if a != 'power' and stray(m, a, names):
        return False
    if a == 'power':
        # Bật/tắt: câu chỉ được gồm động từ, tên thiết bị và từ đệm
        return power_ok(m, act['value'], names) and not extra_words(m, names)
    if HUMIDITY.search(b) or BRIGHT.search(b):
        return False
    if a == 'temp':
        if re.search(r'\b(phần trăm|kênh|âm lượng|hdmi)\b', b) or SWING.search(b) or OFF.search(b):
            return False
        return bool(numbers_in(b)) or not re.search(r'\b(gió|quạt|chế độ|tốc độ|tiếng|hình|cánh)\b', b)
    if a == 'mode':
        return mode_of(_without_devices(m, names)) == act['value'] and not OFF.search(b)
    if a == 'fan':
        return not SWING.search(b) and not OFF.search(b)
    if a == 'volume':
        return not re.search(r'\b(kênh|hình|zoom|chữ|tốc độ)\b', b)
    if a == 'freeze':
        return bool(_freeze(m))
    return True


def measure(m, kind):
    """Số đo cho thao tác do bộ so khớp tìm ra: bỏ dấu thì "nhờ" trùng "nhỏ", "thêm 15" dễ thành "đặt 15"."""
    a = (_temp if kind == 'temp' else _volume)(m) if (TEMP if kind == 'temp' else VOLUME).search(m.body) or (
        kind == 'temp' and numbers_in(m.body)) else None
    return a if a and 'msg' not in a else None
