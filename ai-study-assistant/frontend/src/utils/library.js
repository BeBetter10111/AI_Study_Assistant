// Mirrors backend-ai/app/kids/library.py (codes are what the API stores; names are for display).
export const SUBJECTS = [
  ["toan", "Toán"],
  ["tieng_viet", "Tiếng Việt"],
  ["tieng_anh", "Tiếng Anh"],
  ["tnxh", "Tự nhiên và Xã hội"],
  ["khoa_hoc", "Khoa học"],
  ["lich_su_dia_li", "Lịch sử và Địa lí"],
  ["dao_duc", "Đạo đức"],
  ["tin_hoc", "Tin học"],
  ["cong_nghe", "Công nghệ"],
  ["am_nhac", "Âm nhạc"],
  ["mi_thuat", "Mĩ thuật"],
  ["giao_duc_the_chat", "Giáo dục thể chất"],
  ["hdtn", "Hoạt động trải nghiệm"],
  ["khac", "Khác"],
];

export const SHARED_SERIES = "chung";

// Series a school uses (what a learner picks in their profile).
export const SCHOOL_SERIES = [
  ["ket_noi", "Kết nối tri thức với cuộc sống"],
  ["chan_troi", "Chân trời sáng tạo"],
  ["canh_dieu", "Cánh Diều"],
];

// Series a textbook can be tagged with (admin upload): the school series + "shared by every series".
export const BOOK_SERIES = [...SCHOOL_SERIES, [SHARED_SERIES, "Dùng chung cho mọi bộ sách"]];

export const GRADES = Array.from({ length: 12 }, (_, i) => i + 1);
