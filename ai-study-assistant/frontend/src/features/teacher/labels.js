import { msg } from "../../i18n/language";

// Shared labels of the teacher pages (Thông tư 27 levels, question types) and the Vietnamese number format.
export const LEVELS = ["M1", "M2", "M3"];
export const LEVEL_NAMES = { M1: msg("Mức 1 – Nhận biết"), M2: msg("Mức 2 – Kết nối"), M3: msg("Mức 3 – Vận dụng") };
export const TYPE_NAMES = { mcq: msg("Trắc nghiệm"), dung_sai: msg("Đúng/Sai"), dien_so: msg("Điền số"), dien_nhieu: msg("Điền nhiều ô") };
export const SUBJECT_NAMES = { toan: msg("Toán"), tieng_viet: msg("Tiếng Việt") };
export const TERM_NAMES = {
  giua_hk1: msg("Giữa học kì I"),
  cuoi_hk1: msg("Cuối học kì I"),
  giua_hk2: msg("Giữa học kì II"),
  cuoi_hk2: msg("Cuối học kì II"),
};
export const fmt = (n) => (n === null || n === undefined ? "–" : String(Math.round(n * 100) / 100).replace(".", ","));
