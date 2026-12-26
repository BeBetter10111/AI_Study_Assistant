"""Codes of school subjects and textbook series, used by accounts, the textbook library and the index."""
from typing import Dict

# Subjects of the GDPT 2018 programme (code -> display name). Codes are stored; names are for the UI.
SUBJECTS: Dict[str, str] = {
    "toan": "Toán",
    "tieng_viet": "Tiếng Việt",
    "tieng_anh": "Tiếng Anh",
    "tnxh": "Tự nhiên và Xã hội",
    "khoa_hoc": "Khoa học",
    "lich_su_dia_li": "Lịch sử và Địa lí",
    "dao_duc": "Đạo đức",
    "tin_hoc": "Tin học",
    "cong_nghe": "Công nghệ",
    "am_nhac": "Âm nhạc",
    "mi_thuat": "Mĩ thuật",
    "giao_duc_the_chat": "Giáo dục thể chất",
    "hdtn": "Hoạt động trải nghiệm",
    "khac": "Khác",
}

# Textbook series (bộ sách). "chung" = material shared by every series (e.g. a teacher's handout).
SHARED_SERIES = "chung"
SERIES: Dict[str, str] = {
    "ket_noi": "Kết nối tri thức với cuộc sống",
    "chan_troi": "Chân trời sáng tạo",
    "canh_dieu": "Cánh Diều",
    SHARED_SERIES: "Dùng chung cho mọi bộ sách",
}
