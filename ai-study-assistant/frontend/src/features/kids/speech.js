// Reading aloud for the kids screens (KidChat, KidReading) with the browser's speech engine.

// Text for the speech engine: no emoji, no Markdown symbols.
export const speakable = (text) =>
  (text || "")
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
