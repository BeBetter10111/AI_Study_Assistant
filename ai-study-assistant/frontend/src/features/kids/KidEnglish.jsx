import { useEffect, useState } from "react";
import { kidErrorMessage, listEnglishWords } from "../../services/api";
import KidTvPractice from "./KidTvPractice";
import { KidMascot } from "./KidScenery";
import { canSpeak, speakParts } from "./speech";

// Tiếng Anh (app/kids/english.py): heard, never read — a young child cannot read English.
// * 📖 Học từ: the words of a topic as picture cards; a tap says the English word, then its meaning in Vietnamese.
// * 🎧 Luyện nghe: hear a word, pick its picture (KidTvPractice, bank "english"); missed words come back next time.

const NO_VOICE =
  "Máy này chưa có giọng đọc tiếng Anh hoặc tiếng Việt. Nhờ bố mẹ bấm nút 👨‍👩‍👧 ở góc trên để xem cách cài nhé!";

export default function KidEnglish({ onStar, readAloud }) {
  const [tab, setTab] = useState("learn");
  return (
    <div className="kid-en">
      <div className="kid-en-tabs" role="tablist" aria-label="Tiếng Anh">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "learn"}
          className={`kid-en-tab${tab === "learn" ? " is-on" : ""}`}
          onClick={() => setTab("learn")}
        >
          📖 Học từ
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "listen"}
          className={`kid-en-tab${tab === "listen" ? " is-on" : ""}`}
          onClick={() => setTab("listen")}
        >
          🎧 Luyện nghe
        </button>
      </div>
      {tab === "learn" ? (
        <Learn onPractise={() => setTab("listen")} />
      ) : (
        <KidTvPractice bank="english" onStar={onStar} readAloud={readAloud} />
      )}
    </div>
  );
}

function Learn({ onPractise }) {
  const [topics, setTopics] = useState(null);
  const [error, setError] = useState("");
  const [code, setCode] = useState(null);
  const [said, setSaid] = useState(null); // the word last tapped
  const [note, setNote] = useState("");

  useEffect(() => {
    listEnglishWords()
      .then(({ data }) => {
        setTopics(data);
        setCode(data[0]?.code || null);
      })
      .catch((err) => setError(kidErrorMessage(err, "Chưa tải được từ vựng.")));
  }, []);

  const say = (w) => {
    setSaid(w.word);
    if (!speakParts([{ text: w.word, lang: "en" }, w.meaning])) setNote(NO_VOICE);
  };

  if (error) {
    return (
      <p className="note note--err" role="alert">
        {error}
      </p>
    );
  }
  if (topics === null) return <p className="kid-muted">Đang tải…</p>;
  const topic = topics.find((t) => t.code === code);
  return (
    <div className="kid-en-learn">
      <div className="kid-review-empty">
        <KidMascot size="md" mood="happy" />
        <p className="kid-bubble">Em chạm vào từng hình để nghe tiếng Anh nhé! 👂 Nghe xong thì sang 🎧 Luyện nghe.</p>
      </div>
      {!canSpeak && <p className="kid-muted">{NO_VOICE}</p>}
      {note && <p className="kid-muted">{note}</p>}
      <div className="kid-en-topics">
        {topics.map((t) => (
          <button
            key={t.code}
            type="button"
            className={`kid-en-topic${t.code === code ? " is-on" : ""}`}
            onClick={() => {
              setCode(t.code);
              setSaid(null);
            }}
          >
            {t.title}
          </button>
        ))}
      </div>
      {topic && (
        <div className="kid-en-cards">
          {topic.words.map((w) => (
            <button
              key={w.word}
              type="button"
              className={`kid-en-card${said === w.word ? " is-said" : ""}`}
              onClick={() => say(w)}
              aria-label={`${w.word}: ${w.meaning}`}
            >
              <span className="kid-en-picture" aria-hidden="true">
                {w.picture}
              </span>
              <span className="kid-en-word">{w.word}</span>
              <span className="kid-en-meaning">{w.meaning}</span>
            </button>
          ))}
        </div>
      )}
      <button type="button" className="kid-btn kid-btn--answer kid-en-go" onClick={onPractise}>
        🎧 Luyện nghe ngay
      </button>
    </div>
  );
}
