// Display labels shared by the practice pages (kept out of .jsx files so React Fast Refresh keeps working).
export const DIFFICULTY = {
  easy: { text: "Dễ", tone: "ok" },
  medium: { text: "Trung bình", tone: "warn" },
  hard: { text: "Khó", tone: "err" },
};

export const VERDICT_TONE = { AC: "ok", WA: "err", RE: "err", CE: "err", TLE: "warn", MLE: "warn", OLE: "warn", SE: "" };
export const VERDICT_TEXT = {
  AC: "Đúng", WA: "Sai kết quả", TLE: "Quá thời gian", MLE: "Quá bộ nhớ", RE: "Lỗi khi chạy",
  OLE: "In quá nhiều", CE: "Lỗi cú pháp", SE: "Lỗi hệ thống", SKIPPED: "Bỏ qua",
};

export const TAG_TEXT = {
  sample: "ví dụ", basic: "cơ bản", edge: "biên", min: "nhỏ nhất", max: "lớn nhất", large: "lớn",
  single: "1 phần tử", empty: "rỗng", zero: "số 0", negative: "số âm", random: "ngẫu nhiên", special: "đặc biệt",
};

export const verdictText = (v) => VERDICT_TEXT[v] || v;
export const verdictTone = (v) => VERDICT_TONE[v] ?? "";

// Practice level adapted by the RL agent (backend app/practice/level.py).
export const LEVEL_TEXT = { easy: "Cơ bản", medium: "Trung bình", hard: "Nâng cao" };
