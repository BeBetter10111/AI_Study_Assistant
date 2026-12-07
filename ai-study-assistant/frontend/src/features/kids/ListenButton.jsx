import { useEffect, useRef, useState } from "react";
import { canSpeak, speakVietnamese, stopSpeaking } from "./speech";

// "🔊 Nghe…": reads a text aloud with a Vietnamese voice, or says how to install one. Hidden without speech support.

const NO_VOICE =
  "Máy này chưa có giọng đọc tiếng Việt. Nhờ bố mẹ bấm nút 👨‍👩‍👧 ở góc trên để xem cách cài nhé!";

export default function ListenButton({ text, label, disabled = false }) {
  const [speaking, setSpeaking] = useState(false);
  const [note, setNote] = useState("");
  const mine = useRef(false); // stop on leaving only what this button started
  useEffect(() => () => mine.current && stopSpeaking(), []);
  if (!canSpeak) return null;
  const toggle = () => {
    if (speaking) {
      stopSpeaking();
      setSpeaking(false);
      return;
    }
    const done = () => {
      mine.current = false;
      setSpeaking(false);
    };
    if (speakVietnamese(text, done)) {
      mine.current = true;
      setNote("");
      setSpeaking(true);
    } else setNote(NO_VOICE);
  };
  return (
    <>
      <button
        type="button"
        className="kid-btn kid-btn--ghost kid-rd-listen"
        onClick={toggle}
        disabled={disabled && !speaking}
      >
        {speaking ? "⏹ Dừng đọc" : `🔊 ${label}`}
      </button>
      {note && <p className="kid-muted">{note}</p>}
    </>
  );
}
