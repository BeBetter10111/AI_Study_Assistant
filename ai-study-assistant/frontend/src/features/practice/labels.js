// Display labels shared by the practice pages (kept out of .jsx files so React Fast Refresh keeps working).
export const DIFFICULTY = {
  easy: { text: "Easy", tone: "ok" },
  medium: { text: "Medium", tone: "warn" },
  hard: { text: "Hard", tone: "err" },
};

export const VERDICT_TONE = { AC: "ok", WA: "err", RE: "err", CE: "err", TLE: "warn", MLE: "warn", OLE: "warn", SE: "" };
export const VERDICT_TEXT = {
  AC: "Correct", WA: "Wrong answer", TLE: "Time limit exceeded", MLE: "Memory limit exceeded", RE: "Runtime error",
  OLE: "Output limit exceeded", CE: "Syntax error", SE: "System error", SKIPPED: "Skipped",
};

export const TAG_TEXT = {
  sample: "sample", basic: "basic", edge: "edge", min: "smallest", max: "largest", large: "large",
  single: "single element", empty: "empty", zero: "zero", negative: "negative", random: "random", special: "special",
};

export const verdictText = (v) => VERDICT_TEXT[v] || v;
export const verdictTone = (v) => VERDICT_TONE[v] ?? "";

// Practice level adapted by the RL agent (backend app/practice/level.py).
export const LEVEL_TEXT = { easy: "Basic", medium: "Intermediate", hard: "Advanced" };
