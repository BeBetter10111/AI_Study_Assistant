import { useCallback, useEffect, useRef, useState } from "react";
import { celebrate } from "../practice/celebrate";
import { finishDrill, getErrorMessage, listDrillDecks, startDrill } from "../../services/api";
import { KidMascot } from "./KidScenery";
import ListenButton from "./ListenButton";

// Nhẩm nhanh: a one-minute round on one fact deck (bảng cộng / trừ, bảng nhân / chia — app/kids/drill.py).
// One fact at a time, checked here instantly: the answer is checked as soon as it has as many digits as the right
// answer (or on Enter), so a quick child never waits for a button. A wrong answer shows the right fact for a moment.
// At the end every answer (with its time) goes to the server, which re-checks it, keeps the best score, and turns
// wrong or slow facts into review cards (thẻ ghi nhớ).

const DRILL_INTRO =
  "Chọn một bảng rồi nhẩm thật nhanh trong 1 phút nhé! ⚡ Mỗi lần chơi, em thử vượt kỷ lục của chính mình.";
const typedNumber = (value) => String(value).replace(/[\s.,]/g, "");
const WRONG_PAUSE_MS = 1100;

export default function KidDrill({ onStar }) {
  const [decks, setDecks] = useState(null);
  const [error, setError] = useState("");
  const [round, setRound] = useState(null); // {deck, title, seconds, slow_ms, items}
  const [result, setResult] = useState(null);

  const loadDecks = useCallback(() => {
    listDrillDecks()
      .then(({ data }) => setDecks(data))
      .catch((err) => setError(getErrorMessage(err, "Chưa tải được bảng tính.")));
  }, []);
  useEffect(loadDecks, [loadDecks]);

  const start = (code) => {
    setError("");
    setResult(null);
    startDrill(code)
      .then(({ data }) => setRound(data))
      .catch((err) => setError(getErrorMessage(err, "Chưa bắt đầu được, em thử lại nhé.")));
  };

  const finish = (answers) => {
    const code = round.deck;
    finishDrill(code, answers)
      .then(({ data }) => {
        setResult({ ...data, deck: code, title: round.title });
        if (data.new_best) {
          celebrate(true);
          onStar?.();
        }
        loadDecks();
      })
      .catch((err) => setError(getErrorMessage(err, "Chưa lưu được kết quả.")))
      .finally(() => setRound(null));
  };

  if (round) return <Round round={round} onDone={finish} />;

  return (
    <div className="kid-drill">
      {error && (
        <p className="note note--err" role="alert">
          {error}
        </p>
      )}
      {result ? (
        <Result result={result} onAgain={() => start(result.deck)} onPick={() => setResult(null)} />
      ) : (
        <div className="kid-review-empty">
          <KidMascot size="md" mood="happy" />
          <p className="kid-bubble">{DRILL_INTRO}</p>
          <ListenButton text={DRILL_INTRO} label="Nghe" />
        </div>
      )}
      {!result && decks && (
        <div className="kid-deck-list">
          {decks.map((d) => (
            <button key={d.code} type="button" className="kid-deck" onClick={() => start(d.code)}>
              <span className="kid-deck-title">{d.title}</span>
              <span className="kid-deck-sub">{d.best != null ? `🏆 Kỷ lục: ${d.best} phép` : "Chưa chơi"}</span>
            </button>
          ))}
        </div>
      )}
      {!result && decks === null && !error && <p className="kid-muted">Đang tải…</p>}
    </div>
  );
}

function Round({ round, onDone }) {
  const [index, setIndex] = useState(0);
  const [value, setValue] = useState("");
  const [wrong, setWrong] = useState(null); // the fact just missed, shown with its answer for a moment
  const [left, setLeft] = useState(round.seconds);
  const [right, setRight] = useState(0);
  const answers = useRef([]);
  const shownAt = useRef(Date.now());
  const endsAt = useRef(Date.now() + round.seconds * 1000);
  const done = useRef(false);
  const inputRef = useRef(null);

  const fact = round.items[index % round.items.length];

  const end = useCallback(() => {
    if (done.current) return;
    done.current = true;
    onDone(answers.current);
  }, [onDone]);

  useEffect(() => {
    const timer = setInterval(() => {
      const secs = Math.max(0, Math.ceil((endsAt.current - Date.now()) / 1000));
      setLeft(secs);
      if (secs === 0) end();
    }, 200);
    return () => clearInterval(timer);
  }, [end]);

  useEffect(() => {
    if (!wrong) inputRef.current?.focus();
  }, [wrong, index]);

  const next = () => {
    setIndex((i) => i + 1);
    setValue("");
    shownAt.current = Date.now();
  };

  const answer = (raw) => {
    if (done.current || wrong) return;
    const typed = typedNumber(raw);
    answers.current.push({ q: fact.q, given: typed, ms: Date.now() - shownAt.current });
    if (typed !== "" && Number(typed) === fact.a) {
      setRight((n) => n + 1);
      next();
    } else {
      setWrong(fact);
      setTimeout(() => {
        setWrong(null);
        next();
      }, WRONG_PAUSE_MS);
    }
  };

  const onChange = (e) => {
    const raw = e.target.value.replace(/\D/g, "");
    setValue(raw);
    if (raw.length >= String(fact.a).length) answer(raw); // as many digits as the answer: check right away
  };

  const pct = (left / round.seconds) * 100;
  return (
    <div className="kid-drill kid-drill--live">
      <div className="kid-drill-top">
        <span className="kid-drill-title">⚡ {round.title}</span>
        <span className={`kid-drill-clock${left <= 10 ? " is-low" : ""}`}>⏱ {left}s</span>
        <span className="kid-drill-score">✅ {right}</span>
      </div>
      <div className="kid-drill-bar" aria-hidden="true">
        <span style={{ width: `${pct}%` }} />
      </div>
      <form
        className={`kid-drill-card${wrong ? " is-wrong" : ""}`}
        onSubmit={(e) => {
          e.preventDefault();
          answer(value);
        }}
      >
        {wrong ? (
          <p className="kid-drill-fact" role="status">
            {wrong.q} = <b>{wrong.a}</b>
          </p>
        ) : (
          <>
            <span className="kid-drill-fact">{fact.q} =</span>
            <input
              ref={inputRef}
              className="kid-ws-input kid-drill-input"
              inputMode="numeric"
              autoComplete="off"
              value={value}
              onChange={onChange}
              aria-label={`Kết quả của ${fact.q}`}
            />
          </>
        )}
      </form>
      <div className="kid-drill-actions">
        <button type="button" className="kid-btn kid-btn--ghost" onClick={() => answer("")} disabled={Boolean(wrong)}>
          ⏭ Bỏ qua
        </button>
        <button type="button" className="kid-btn kid-btn--ghost" onClick={end}>
          🏁 Dừng
        </button>
      </div>
    </div>
  );
}

function Result({ result, onAgain, onPick }) {
  return (
    <div className="kid-drill-result">
      <div className="kid-review-empty">
        <KidMascot size="md" mood={result.new_best ? "cheer" : "happy"} />
        <p className="kid-bubble">{result.message}</p>
      </div>
      <p className="kid-drill-big">
        <b>{result.correct}</b> phép đúng / {result.answered} phép đã làm
      </p>
      {result.missed.length > 0 && (
        <section className="kid-drill-list">
          <h3>❌ Em cần nhớ lại</h3>
          <p>
            {result.missed.map((m) => (
              <span key={m.q} className="kid-drill-chip">
                {m.q} = <b>{m.a}</b>
              </span>
            ))}
          </p>
        </section>
      )}
      {result.slow.length > 0 && (
        <section className="kid-drill-list">
          <h3>🐢 Em biết rồi, cần nhớ nhanh hơn</h3>
          <p>
            {result.slow.map((q) => (
              <span key={q} className="kid-drill-chip">
                {q}
              </span>
            ))}
          </p>
        </section>
      )}
      {(result.missed.length > 0 || result.slow.length > 0) && (
        <p className="kid-muted">🃏 Mình đã thêm các phép này vào Thẻ ghi nhớ để em ôn vào ngày mai.</p>
      )}
      <div className="kid-drill-actions">
        <button type="button" className="kid-btn kid-btn--answer" onClick={onAgain} autoFocus>
          🔁 Chơi lại bảng này
        </button>
        <button type="button" className="kid-btn kid-btn--ghost" onClick={onPick}>
          📋 Chọn bảng khác
        </button>
      </div>
    </div>
  );
}
