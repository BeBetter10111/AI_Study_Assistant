import { useEffect } from "react";

// Reading aloud for the kids screens (KidChat, KidReading, Học vần, Chính tả, lớp 1 home…) with the browser's speech
// engine.

// Text for the speech engine: no emoji, no Markdown symbols, signs said as words.
// Signs between spaces ("7 > 5", "3 + 4 = 7") are read as words: the engine skips or misreads them.
const SIGN_WORDS = { ">": "lớn hơn", "<": "bé hơn", "=": "bằng", "+": "cộng", "−": "trừ", "×": "nhân" };

export const speakable = (text) =>
  (text || "")
    .replace(/ ([><=+−×]) /g, (_, sign) => ` ${SIGN_WORDS[sign]} `)
    .replace(/\p{Extended_Pictographic}|‍|️/gu, "")
    .replace(/[*#`_>|]/g, "")
    .replace(/\s+/g, " ")
    .trim();

export const canSpeak = typeof window !== "undefined" && "speechSynthesis" in window;

// The browser's Vietnamese voice, best first. Without one, Chrome reads Vietnamese with an English voice, which a
// child cannot understand, so we never speak without it. Edge's online voices (HoaiMy, NamMinh) sound the best.
export const pickVietnameseVoice = () => {
  if (!canSpeak) return null;
  const vi = window.speechSynthesis.getVoices().filter((v) => /^vi([-_]|$)/i.test(v.lang));
  const score = (v) => (/natural|online|hoaimy|namminh/i.test(v.name) ? 3 : /google/i.test(v.name) ? 2 : 1);
  return vi.sort((a, b) => score(b) - score(a))[0] || null;
};

// Speak `text` in Vietnamese, a little slower for young listeners. False when this device has no Vietnamese voice.
export const speakVietnamese = (text, onEnd) => {
  const voice = pickVietnameseVoice();
  if (!voice) return false;
  const synth = window.speechSynthesis;
  synth.cancel();
  const utter = new SpeechSynthesisUtterance(speakable(text));
  utter.voice = voice;
  utter.lang = voice.lang;
  utter.rate = 0.9;
  utter.onend = () => onEnd?.();
  utter.onerror = () => onEnd?.();
  synth.speak(utter);
  return true;
};

export const stopSpeaking = () => {
  if (canSpeak) window.speechSynthesis.cancel();
};

// A sum as it is said: "7 − 3" → "7 trừ 3" (the speech engine reads "−", "×", ":" badly or not at all).
const MATH_WORDS = { "+": "cộng", "−": "trừ", "-": "trừ", "×": "nhân", ":": "chia", "=": "bằng" };
export const sayMath = (sum) => (sum || "").replace(/[+−\-×:=]/g, (op) => ` ${MATH_WORDS[op]} `).replace(/\s+/g, " ").trim();

// Read `text` aloud whenever it changes, while `enabled` (lớp 1: a child who cannot read yet). Silent on a device
// without a Vietnamese voice: the 🔊 buttons say how to install one. Stops when the component leaves.
export function useSpeakOnShow(text, enabled) {
  useEffect(() => {
    if (!enabled || !text) return undefined;
    // A moment's delay: an answer's "Đúng rồi!" is not cut off by the next question, and a quick tap-through
    // does not queue up speech.
    const timer = setTimeout(() => speakVietnamese(text), 250);
    return () => {
      clearTimeout(timer);
      stopSpeaking();
    };
  }, [text, enabled]);
}
