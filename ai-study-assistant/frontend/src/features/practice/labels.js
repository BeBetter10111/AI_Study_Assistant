import { msg } from "../../i18n/language";

// Display labels shared by the practice pages (kept out of .jsx files so React Fast Refresh keeps working).
export const DIFFICULTY = {
  easy: { text: msg("Easy"), tone: "ok" },
  medium: { text: msg("Medium"), tone: "warn" },
  hard: { text: msg("Hard"), tone: "err" },
};

export const VERDICT_TONE = { AC: "ok", WA: "err", RE: "err", CE: "err", TLE: "warn", MLE: "warn", OLE: "warn", SE: "" };
export const VERDICT_TEXT = {
  AC: msg("Correct"), WA: msg("Wrong answer"), TLE: msg("Time limit exceeded"), MLE: msg("Memory limit exceeded"), RE: msg("Runtime error"),
  OLE: msg("Output limit exceeded"), CE: msg("Syntax error"), SE: msg("System error"), SKIPPED: msg("Skipped"),
};

export const TAG_TEXT = {
  sample: msg("sample"), basic: msg("basic"), edge: msg("edge"), min: msg("smallest"), max: msg("largest"), large: msg("large"),
  single: msg("single element"), empty: msg("empty"), zero: msg("zero"), negative: msg("negative"), random: msg("random"), special: msg("special"),
};

export const verdictText = (v) => VERDICT_TEXT[v] || v;
export const verdictTone = (v) => VERDICT_TONE[v] ?? "";

// Practice level adapted by the RL agent (backend app/practice/level.py).
export const LEVEL_TEXT = { easy: msg("Basic"), medium: msg("Intermediate"), hard: msg("Advanced") };
