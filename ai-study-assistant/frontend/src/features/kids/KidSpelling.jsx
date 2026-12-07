import { useCallback, useEffect, useRef, useState } from "react";
import { celebrate } from "../practice/celebrate";
import { finishSpelling, getErrorMessage, listSpellingTopics, startSpelling } from "../../services/api";
import { KidMascot } from "./KidScenery";

// Chính tả (Tiếng Việt): a short session on the spellings pupils mix up (c / k, ch / tr, s / x, dấu hỏi / ngã…,
// app/kids/spelling.py). Each item is a phrase with one gap and two or three choices. A right choice fills the gap
// and moves on; a wrong one shows the word written correctly and the rule (or mẹo), and waits for "Tiếp" so the
// child reads it. At the end the answers go to the server, which re-checks them and keeps them: missed words come
// back first in the next session, and the parent's report shows each topic.

const RIGHT_PAUSE_MS = 700;
const GAP = "_";

function Phrase({ text, fill, state }) {
  const [before, after] = text.split(GAP);
  return (
    <p className="kid-sp-phrase">
      {before}
      <span className={`kid-sp-gap${state ? ` is-${state}` : ""}`}>{fill || "?"}</span>
      {after}
    </p>
  );
}

export default function KidSpelling({ onStar }) {
  const [topics, setTopics] = useState(null);
  const [error, setError] = useState("");
  const [session, setSession] = useState(null); // {topic, title, items}
  const [result, setResult] = useState(null);

  const loadTopics = useCallback(() => {
    listSpellingTopics()
      .then(({ data }) => setTopics(data))
      .catch((err) => setError(getErrorMessage(err, "Chưa tải được bài chính tả.")));
  }, []);
  useEffect(loadTopics, [loadTopics]);

  const start = (topic) => {
    setError("");
    setResult(null);
    startSpelling(topic)
      .then(({ data }) => setSession(data))
      .catch((err) => setError(getErrorMessage(err, "Chưa bắt đầu được, em thử lại nhé.")));
  };

  const finish = (answers) => {
    const topic = session.topic;
    finishSpelling(answers)
      .then(({ data }) => {
        setResult({ ...data, topic });
        if (data.star) {
          celebrate(data.correct === data.total);
          onStar?.();
        }
        loadTopics();
      })
      .catch((err) => setError(getErrorMessage(err, "Chưa lưu được kết quả.")))
      .finally(() => setSession(null));
  };

  if (session) return <Session session={session} onDone={finish} onQuit={() => setSession(null)} />;

  return (
    <div className="kid-drill">
      {error && (
        <p className="note note--err" role="alert">
          {error}
        </p>
      )}
      {result ? (
        <Result result={result} onAgain={() => start(result.topic)} onPick={() => setResult(null)} />
      ) : (
        <div className="kid-review-empty">
          <KidMascot size="md" mood="happy" />
          <p className="kid-bubble">
            Mình cùng luyện viết đúng chính tả nhé! ✍️ Em chọn chữ đúng để điền vào chỗ trống. Từ nào em viết sai, lần
            sau mình sẽ hỏi lại.
          </p>
        </div>
      )}
      {!result && topics && (
        <>
          <button type="button" className="kid-btn kid-btn--answer kid-sp-mix" onClick={() => start(null)}>
            🎲 Trộn các bài (nên chọn)
          </button>
          <div className="kid-deck-list">
            {topics.map((t) => (
              <button
                key={t.code}
                type="button"
                className={`kid-deck${t.weak ? " is-weak" : ""}`}
                onClick={() => start(t.code)}
              >
                <span className="kid-deck-title">{t.title}</span>
                <span className="kid-deck-sub">
                  {t.weak ? "🎯 Cần ôn thêm" : t.accuracy != null ? `✅ Đúng ${t.accuracy}%` : "Chưa luyện"}
                </span>
              </button>
            ))}
          </div>
        </>
      )}
      {!result && topics === null && !error && <p className="kid-muted">Đang tải…</p>}
    </div>
  );
}

function Session({ session, onDone, onQuit }) {
  const [index, setIndex] = useState(0);
  const [answers, setAnswers] = useState([]);
  const [picked, setPicked] = useState(null); // the choice for the current item, once made
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []); // leaving mid-pause must not finish the session
  const item = session.items[index];
  const last = index === session.items.length - 1;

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
    <div className="kid-drill kid-drill--live">
      <div className="kid-drill-top">
        <span className="kid-drill-title">✍️ {session.title}</span>
        <span>
          Câu {index + 1}/{session.items.length}
        </span>
      </div>
      <div className="kid-drill-bar" aria-hidden="true">
        <span style={{ width: `${(index / session.items.length) * 100}%` }} />
      </div>
      <div className={`kid-drill-card kid-sp-card${wrong ? " is-wrong" : ""}`}>
        <Phrase
          text={item.text}
          fill={picked === null ? null : item.answer}
          state={picked === null ? null : wrong ? "fixed" : "right"}
        />
      </div>
      {picked === null ? (
        <div className="kid-sp-options" role="group" aria-label="Chọn chữ đúng">
          {item.options.map((o) => (
            <button key={o} type="button" className="kid-sp-option" onClick={() => choose(o)}>
              {o}
            </button>
          ))}
        </div>
      ) : wrong ? (
        <div className="kid-sp-feedback" role="status">
          <p>
            Em chọn <s>{picked}</s>. Viết đúng là: <b>{item.text.replace(GAP, item.answer)}</b>
          </p>
          <p className="kid-sp-rule">💡 {item.rule}</p>
          <button type="button" className="kid-btn kid-btn--answer" onClick={() => next(answers)} autoFocus>
            {last ? "Xem kết quả" : "Tiếp →"}
          </button>
        </div>
      ) : (
        <p className="kid-sp-feedback is-right" role="status">
          🎉 Đúng rồi!
        </p>
      )}
      <div className="kid-drill-actions">
        <button type="button" className="kid-btn kid-btn--ghost" onClick={onQuit}>
          ↩ Chọn bài khác
        </button>
      </div>
    </div>
  );
}

function Result({ result, onAgain, onPick }) {
  const rules = [...new Map(result.missed.map((m) => [m.rule, m])).values()];
  return (
    <div className="kid-drill-result">
      <div className="kid-review-empty">
        <KidMascot size="md" mood={result.star ? "cheer" : "happy"} />
        <p className="kid-bubble">{result.message}</p>
      </div>
      <p className="kid-drill-big">
        <b>{result.correct}</b> / {result.total} từ đúng
      </p>
      {result.missed.length > 0 && (
        <section className="kid-drill-list">
          <h3>📝 Em nhớ viết đúng các từ này nhé</h3>
          <p>
            {result.missed.map((m) => (
              <span key={m.id} className="kid-drill-chip">
                {m.full}
              </span>
            ))}
          </p>
          {rules.map((m) => (
            <p key={m.rule} className="kid-sp-rule">
              💡 {m.rule}
            </p>
          ))}
          <p className="kid-muted">🔁 Lần sau mình sẽ hỏi lại các từ này.</p>
        </section>
      )}
      <div className="kid-drill-actions">
        <button type="button" className="kid-btn kid-btn--answer" onClick={onAgain} autoFocus>
          🔁 Luyện thêm một lượt
        </button>
        <button type="button" className="kid-btn kid-btn--ghost" onClick={onPick}>
          📋 Chọn bài khác
        </button>
      </div>
    </div>
  );
}
