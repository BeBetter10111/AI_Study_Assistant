import { useEffect } from "react";

// Reading aloud for the kids screens (KidChat, KidReading, Học vần, Chính tả, lớp 1 home…) with the browser's speech
// engine.

// Text for the speech engine: no emoji, no Markdown symbols, signs said as words.
// Signs between spaces ("7 > 5", "3 + 4 = 7") are read as words: the engine skips or misreads them.
// Also: a choice that is only a sign (">") is said as a word, a blank "?" as "mấy", "…" as "chỗ chấm", "8 cm" as
// "8 xăng-ti-mét" (the ASCII "-" of a sum, "8 - 3", is "trừ" like "−").
const SIGN_WORDS = { ">": "lớn hơn", "<": "bé hơn", "=": "bằng", "+": "cộng", "−": "trừ", "-": "trừ", "×": "nhân" };

export const speakable = (text) =>
  (text || "")
    .replace(/^\s*([><=])\s*$/, (_, sign) => SIGN_WORDS[sign])
    .replace(/(\S) ([><=+−\-×]) (?=\S)/g, (_, before, sign) => `${before} ${SIGN_WORDS[sign]} `)
    .replace(/(^|\s)\?(?=\s|$|[.,:])/g, "$1mấy")
    .replace(/…/g, " chỗ chấm ")
    .replace(/(\d|mấy)\s*cm\b/g, "$1 xăng-ti-mét")
    .replace(/\p{Extended_Pictographic}|‍|️/gu, "")
    .replace(/[*#`_>|]/g, "")
    .replace(/\s+/g, " ")
    .trim();

export const canSpeak = typeof window !== "undefined" && "speechSynthesis" in window;

// The browser's voice for a language ("vi", "en"), best first. Without a Vietnamese one, Chrome reads Vietnamese
// with an English voice, which a child cannot understand, so we never speak a language without its own voice.
// Edge's online voices (HoaiMy, NamMinh; Aria, Jenny…) sound the best. English: American or British first.
const LANG = { vi: /^vi([-_]|$)/i, en: /^en([-_]|$)/i };
export const pickVoice = (lang = "vi") => {
  if (!canSpeak) return null;
  const voices = window.speechSynthesis.getVoices().filter((v) => LANG[lang].test(v.lang));
  const score = (v) =>
    (/natural|online|hoaimy|namminh/i.test(v.name) ? 4 : /google/i.test(v.name) ? 2 : 1) +
    (lang === "en" && /^en[-_](us|gb)/i.test(v.lang) ? 1 : 0);
  return voices.sort((a, b) => score(b) - score(a))[0] || null;
};
export const pickVietnameseVoice = () => pickVoice("vi");

// Reading speed (1 = the voice's normal speed): slow for young listeners, English slower still.
// `label`: a short name said by itself ("Toán", "Học vần"), which sounds rushed at the speed of a sentence.
export const SPEECH_RATE = { vi: 0.7, en: 0.65, label: 0.5 };

// Speak several parts one after another, each in its own language: [{text, lang: "vi" | "en"}] (a plain string is
// Vietnamese), at SPEECH_RATE or the part's own `rate`. False, and silent, when this device lacks
// a voice for one of the languages.
export const speakParts = (parts, onEnd) => {
  const list = (Array.isArray(parts) ? parts : [parts])
    .map((p) => (typeof p === "string" ? { text: p, lang: "vi" } : p))
    .map((p) => ({ ...p, text: speakable(p.text) }))
    .filter((p) => p.text);
  if (!list.length) return false;
  const voices = list.map((p) => pickVoice(p.lang || "vi"));
  if (voices.some((v) => !v)) return false;
  const synth = window.speechSynthesis;
  synth.cancel();
  list.forEach((p, i) => {
    const utter = new SpeechSynthesisUtterance(p.text);
    utter.voice = voices[i];
    utter.lang = voices[i].lang;
    utter.rate = p.rate || SPEECH_RATE[p.lang || "vi"];
    if (i === list.length - 1) {
      utter.onend = () => onEnd?.();
      utter.onerror = () => onEnd?.();
    }
    synth.speak(utter);
  });
  return true;
};

// Speak `text` in Vietnamese. False when this device has no Vietnamese voice.
export const speakVietnamese = (text, onEnd) => speakParts([{ text, lang: "vi" }], onEnd);

// Say a short name (a tile's title), extra slowly.
export const speakLabel = (text) => speakParts([{ text, lang: "vi", rate: SPEECH_RATE.label }]);

export const stopSpeaking = () => {
  if (canSpeak) window.speechSynthesis.cancel();
};

// A sum as it is said: "7 − 3" → "7 trừ 3" (the speech engine reads "−", "×", ":" badly or not at all).
const MATH_WORDS = { "+": "cộng", "−": "trừ", "-": "trừ", "×": "nhân", ":": "chia", "=": "bằng" };
export const sayMath = (sum) => (sum || "").replace(/[+−\-×:=]/g, (op) => ` ${MATH_WORDS[op]} `).replace(/\s+/g, " ").trim();

// Read `content` (a text, or parts as for speakParts) aloud whenever it changes, while `enabled` (lớp 1: a child who
// cannot read yet). Silent on a device without the voice: the 🔊 buttons say how to install one. Stops when the
// component leaves.
export function useSpeakOnShow(content, enabled) {
  const key = content && typeof content !== "string" ? JSON.stringify(content) : content;
  useEffect(() => {
    if (!enabled || !key) return undefined;
    // A moment's delay: an answer's "Đúng rồi!" is not cut off by the next question, and a quick tap-through
    // does not queue up speech.
    const timer = setTimeout(() => speakParts(key.startsWith("[") ? JSON.parse(key) : key), 250);
    return () => {
      clearTimeout(timer);
      stopSpeaking();
    };
  }, [key, enabled]);
}
