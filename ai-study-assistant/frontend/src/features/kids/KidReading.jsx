import { useCallback, useEffect, useRef, useState } from "react";
import { celebrate } from "../practice/celebrate";
import { finishTvPractice, getErrorMessage, listReadingPassages, startReading } from "../../services/api";
import { KidMascot } from "./KidScenery";
import { canSpeak, speakVietnamese, stopSpeaking } from "./speech";

// Đọc hiểu (app/kids/reading.py): a short passage for the grade, then its questions one at a time, the passage staying
// on screen. After a wrong answer the sentence of the passage that answers it is highlighted ("look back in the
// text"), or a hint for the reading skill is shown, and the child moves on with "Tiếp". The passage and each question
// can be read aloud for children who are still learning to read. Answers are re-checked and stored by the server.

const RIGHT_PAUSE_MS = 800;
const NO_VOICE =
  "Máy này chưa có giọng đọc tiếng Việt. Nhờ bố mẹ bấm nút 👨‍👩‍👧 ở góc trên để xem cách cài nhé!";

function ListenButton({ text, label }) {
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
      <button type="button" className="kid-btn kid-btn--ghost kid-rd-listen" onClick={toggle}>
        {speaking ? "⏹ Dừng đọc" : `🔊 ${label}`}
      </button>
      {note && <p className="kid-muted">{note}</p>}
    </>
  );
}

// The passage, with one sentence highlighted.
function PassageText({ text, highlight }) {
  const at = highlight ? text.indexOf(highlight) : -1;
  if (at < 0) return <p className="kid-rd-text">{text}</p>;
  return (
    <p className="kid-rd-text">
      {text.slice(0, at)}
      <mark className="kid-rd-mark">{highlight}</mark>
      {text.slice(at + highlight.length)}
    </p>
  );
}

export default function KidReading({ onStar }) {
  const [passages, setPassages] = useState(null);
  const [error, setError] = useState("");
  const [reading, setReading] = useState(null); // {id, title, grade, text, items}
  const [result, setResult] = useState(null);

  const load = useCallback(() => {
    listReadingPassages()
      .then(({ data }) => setPassages(data))
      .catch((err) => setError(getErrorMessage(err, "Chưa tải được bài đọc.")));
  }, []);
  useEffect(load, [load]);

  const start = (passage) => {
    setError("");
    setResult(null);
    startReading(passage)
      .then(({ data }) => setReading(data))
      .catch((err) => setError(getErrorMessage(err, "Chưa mở được bài đọc, em thử lại nhé.")));
  };

  const finish = (answers) => {
    const { id, title } = reading;
    finishTvPractice("reading", answers)
      .then(({ data }) => {
        setResult({ ...data, id, title });
        if (data.star) {
          celebrate(data.correct === data.total);
          onStar?.();
        }
        load();
      })
      .catch((err) => setError(getErrorMessage(err, "Chưa lưu được kết quả.")))
      .finally(() => setReading(null));
  };

  if (reading) return <Reading reading={reading} onDone={finish} onQuit={() => setReading(null)} />;

  return (
    <div className="kid-drill">
      {error && (
        <p className="note note--err" role="alert">
          {error}
        </p>
      )}
      {result ? (
        <Result result={result} onAgain={() => start(result.id)} onNext={() => start(null)} onPick={() => setResult(null)} />
      ) : (
        <div className="kid-review-empty">
          <KidMascot size="md" mood="happy" />
          <p className="kid-bubble">
            Mình cùng đọc truyện nhé! 📚 Em đọc thật kĩ bài, rồi trả lời từng câu hỏi. Quên thì cứ đọc lại bài, bài
            luôn ở ngay trên câu hỏi.
          </p>
        </div>
      )}
      {!result && passages && (
        <>
          <button type="button" className="kid-btn kid-btn--answer kid-sp-mix" onClick={() => start(null)}>
            📖 Đọc bài mới (nên chọn)
          </button>
          <div className="kid-deck-list">
            {passages.map((p) => (
              <button key={p.id} type="button" className="kid-deck" onClick={() => start(p.id)}>
                <span className="kid-deck-title">{p.title}</span>
                <span className="kid-deck-sub">
                  Lớp {p.grade} ·{" "}
                  {p.last_total != null ? `✅ Lần trước ${p.last_correct}/${p.last_total}` : "Chưa đọc"}
                </span>
              </button>
            ))}
          </div>
        </>
      )}
      {!result && passages === null && !error && <p className="kid-muted">Đang tải…</p>}
    </div>
  );
}

function Reading({ reading, onDone, onQuit }) {
  const [index, setIndex] = useState(0);
  const [answers, setAnswers] = useState([]);
  const [picked, setPicked] = useState(null);
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);
  const item = reading.items[index];
  const last = index === reading.items.length - 1;

  const next = useCallback(
    (all) => {
      setPicked(null);
      if (last) onDone(all);
      else setIndex((i) => i + 1);
    },
    [last, onDone],
  );

  const choose = (option) => {
    if (picked !== null) return;
    const all = [...answers, { id: item.id, given: option }];
    setPicked(option);
    setAnswers(all);
    if (option === item.answer) timer.current = setTimeout(() => next(all), RIGHT_PAUSE_MS);
  };

  const wrong = picked !== null && picked !== item.answer;
  return (
    <div className="kid-drill kid-drill--live kid-rd">
      <div className="kid-drill-top">
        <span className="kid-drill-title">📚 {reading.title}</span>
        <span>
          Câu {index + 1}/{reading.items.length}
        </span>
      </div>
      <article className="kid-rd-passage">
        <PassageText text={reading.text} highlight={wrong ? item.evidence : null} />
        <ListenButton text={`${reading.title}. ${reading.text}`} label="Nghe đọc bài" />
      </article>
      <section className={`kid-rd-question${wrong ? " is-wrong" : ""}`}>
        <p className="kid-rd-ask">
          {index + 1}. {item.text}
        </p>
        <ListenButton key={item.id} text={`${item.text} ${item.options.join(". ")}`} label="Nghe câu hỏi" />
        <div className="kid-rd-options" role="group" aria-label="Chọn câu trả lời đúng">
          {item.options.map((o) => (
            <button
              key={o}
              type="button"
              className={`kid-rd-option${picked !== null && o === item.answer ? " is-right" : ""}${
                o === picked && wrong ? " is-wrong" : ""
              }`}
              onClick={() => choose(o)}
              disabled={picked !== null}
            >
              {o}
            </button>
          ))}
        </div>
        {wrong && (
          <div className="kid-sp-feedback" role="status">
            <p className="kid-sp-rule">
              {item.evidence ? "👀 Câu trả lời nằm ở câu được tô vàng trong bài. Em đọc lại nhé!" : `💡 ${item.rule}`}
            </p>
            <button type="button" className="kid-btn kid-btn--answer" onClick={() => next(answers)} autoFocus>
              {last ? "Xem kết quả" : "Tiếp →"}
            </button>
          </div>
        )}
        {picked !== null && !wrong && (
          <p className="kid-sp-feedback is-right" role="status">
            🎉 Đúng rồi!
          </p>
        )}
      </section>
      <div className="kid-drill-actions">
        <button type="button" className="kid-btn kid-btn--ghost" onClick={onQuit}>
          ↩ Chọn bài khác
        </button>
      </div>
    </div>
  );
}

function Result({ result, onAgain, onNext, onPick }) {
  return (
    <div className="kid-drill-result">
      <div className="kid-review-empty">
        <KidMascot size="md" mood={result.star ? "cheer" : "happy"} />
        <p className="kid-bubble">{result.message}</p>
      </div>
      <p className="kid-drill-big">
        <b>{result.correct}</b> / {result.total} câu đúng · {result.title}
      </p>
      {result.missed.length > 0 && (
        <section className="kid-drill-list">
          <h3>📝 Em xem lại các câu này nhé</h3>
          <ul className="kid-rd-missed">
            {result.missed.map((m) => (
              <li key={m.id}>
                {m.text} <b>→ {m.answer}</b>
              </li>
            ))}
          </ul>
          <p className="kid-muted">🔁 Đọc hết các bài mới, mình sẽ cho em đọc lại bài này.</p>
        </section>
      )}
      <div className="kid-drill-actions">
        <button type="button" className="kid-btn kid-btn--answer" onClick={onNext} autoFocus>
          📖 Đọc bài mới
        </button>
        <button type="button" className="kid-btn kid-btn--ghost" onClick={onAgain}>
          🔁 Đọc lại bài này
        </button>
        <button type="button" className="kid-btn kid-btn--ghost" onClick={onPick}>
          📋 Chọn bài khác
        </button>
      </div>
    </div>
  );
}
