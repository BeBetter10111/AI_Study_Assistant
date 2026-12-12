// Shared labels of the teacher pages (Thông tư 27 levels, question types) and the Vietnamese number format.
export const LEVELS = ["M1", "M2", "M3"];
export const LEVEL_NAMES = { M1: "Mức 1 – Nhận biết", M2: "Mức 2 – Kết nối", M3: "Mức 3 – Vận dụng" };
export const TYPE_NAMES = { mcq: "Trắc nghiệm", dung_sai: "Đúng/Sai", dien_so: "Điền số" };
export const SUBJECT_NAMES = { toan: "Toán", tieng_viet: "Tiếng Việt" };
export const TERM_NAMES = {
  giua_hk1: "Giữa học kì I",
  cuoi_hk1: "Cuối học kì I",
  giua_hk2: "Giữa học kì II",
  cuoi_hk2: "Cuối học kì II",
};
export const fmt = (n) => (n === null || n === undefined ? "–" : String(Math.round(n * 100) / 100).replace(".", ","));
