// Interface language of the grown-up screens (Vietnamese by default, English on request). The children's screens
// (features/kids) are always Vietnamese and do not use this.
//
// The key of a text is the text itself, as written in the code: a screen written in English calls t("New chat") and
// vi.js gives the Vietnamese; a screen written in Vietnamese calls t("Trường học") and en.js gives the English. A
// missing entry shows the text as written. "{name}" in a text is replaced by vars.name.
import { createContext } from "react";
import en from "./en";
import vi from "./vi";

const KEY = "ui_language";
export const LANGUAGES = ["vi", "en"];

export const getLanguage = () => {
  try {
    const saved = localStorage.getItem(KEY);
    return LANGUAGES.includes(saved) ? saved : "vi";
  } catch {
    return "vi";
  }
};

export const saveLanguage = (lang) => {
  try {
    localStorage.setItem(KEY, lang);
  } catch {
    /* storage unavailable: the choice lasts for this session */
  }
  document.documentElement.lang = lang;
};

// Marks a text kept in a constant outside a component so the checker finds it; translate it where it is shown: t(x).
export const msg = (text) => text;

const DICTIONARIES = { vi, en };

export const translate = (lang, text, vars) => {
  const found = DICTIONARIES[lang]?.[text];
  let out = found === undefined ? text : found;
  if (vars) out = out.replace(/\{(\w+)\}/g, (m, k) => (vars[k] === undefined ? m : String(vars[k])));
  return out;
};

export const LanguageContext = createContext({ lang: "vi", setLang: () => {} });
