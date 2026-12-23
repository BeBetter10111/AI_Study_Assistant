import { useEffect, useMemo, useRef, useState } from "react";
import { getClassExam, kidErrorMessage, listClassExams, submitClassExam } from "../../services/api";
import KidExamPhotos from "./KidExamPhotos";
import FillLines from "./FillLines";
import Figures from "./KidFigure";
import { blanksIn, figureWords } from "./figures";
import ListenButton from "./ListenButton";
import { speakVietnamese, stopSpeaking, useSpeakOnShow } from "./speech";

const LETTERS = "ABCD";
const noPictures = figureWords; // pictures left out of what is read, a row of animals read by name
const fmt = (n) => String(Math.round(n * 100) / 100).replace(".", ",");

// What the voice reads for one question: the question, then the options / statements (lớp 1 cannot read yet).
const spoken = (item) => {
  const parts = [noPictures(item.question)];
  (item.options || []).forEach((o, i) => parts.push(`${LETTERS[i]}: ${noPictures(o)}.`));
  if (item.type === "dien_nhieu") {
    // a line of blanks only (xếp thứ tự) has nothing to read
    item.statements.filter((s) => /[^?,\s]/.test(s)).forEach((s) => parts.push(`${noPictures(s)}.`));
  } else {
    (item.statements || []).forEach((s, i) => parts.push(`Ý ${String.fromCharCode(97 + i)}: ${noPictures(s)}.`));
  }
  return parts.join(" ");
};

const answered = (item, value) => {
  if (item.type === "dung_sai") return Array.isArray(value) && value.length === item.statements.length && value.every((v) => v !== null && v !== undefined);
  if (item.type === "dien_nhieu") return Array.isArray(value) && value.every((v) => v !== "");
  if (item.type === "dien_so") return value !== undefined && value !== "";
  return value !== undefined && value !== null;
};

// Class practice tests a teacher published: the list, one question per screen (read aloud), then the score.
export default function KidClassExam({ onStar, readAloud }) {
  const [exams, setExams] = useState(null);
  const [error, setError] = useState(null);
  const [exam, setExam] = useState(null);
  const [onScreen, setOnScreen] = useState(false); // false: still choosing between screen and paper
  const [result, setResult] = useState(null);

  const load = () =>
    listClassExams()
      .then((res) => setExams(res.data))
      .catch((err) => setError(kidErrorMessage(err, "Chưa tải được bài kiểm tra.")));

  useEffect(() => {
    load();
    return stopSpeaking;
  }, []);

  const open = async (e) => {
    setError(null);
    try {
      const res = await getClassExam(e.id);
      setExam(res.data);
      setOnScreen(false);
      setResult(null);
    } catch (err) {
      setError(kidErrorMessage(err, "Chưa mở được bài này."));
    }
  };

  if (result) {
    return (
      <ExamResult
        result={result}
        readAloud={readAloud}
        onBack={() => {
          setResult(null);
          setExam(null);
          load();
        }}
      />
    );
  }
  if (exam && !onScreen) {
    return (
      <KidExamPhotos
        exam={exam}
        onScreen={() => setOnScreen(true)}
        onResult={setResult}
        onCancel={() => {
          setExam(null);
          load();
        }}
      />
    );
  }
  if (exam) {
    return (
      <ExamRunner
        exam={exam}
        readAloud={readAloud}
        onCancel={() => setOnScreen(false)}
        onDone={(r) => {
          // Stars for the first attempt only (the server counts them too): practising again does not farm stars.
          if (r.first) r.items.filter((it) => it.correct).forEach(() => onStar?.());
          setResult(r);
        }}
      />
    );
  }
  return (
    <div className="kid-ce">
      {error && <p className="kid-error" role="alert">{error}</p>}
      {exams === null && !error && <p className="kid-muted">Đang tải…</p>}
      {exams && !exams.length && (
        <div className="kid-empty">
          <div className="kid-hero-emoji" aria-hidden="true">📭</div>
          <p>Thầy cô chưa giao bài kiểm tra nào.</p>
        </div>
      )}
      <div className="kid-deck-list">
        {(exams || []).map((e) => (
          <button key={e.id} type="button" className="kid-deck" onClick={() => open(e)} disabled={!e.open && !e.attempts && !e.photo_status}>
            <span className="kid-deck-title">
              {e.subject === "toan" ? "🔢" : "🔤"} {e.title}
            </span>
            <span className="kid-deck-sub">
              {e.subject_title} · {e.questions} câu{e.duration_min ? ` · ${e.duration_min} phút` : ""}
              {e.best !== null && e.best !== undefined ? ` · Điểm cao nhất: ${fmt(e.best)}` : ""}
              {["reading", "review"].includes(e.photo_status) ? " · 📨 Chờ thầy cô xem ảnh" : ""}
              {e.photo_status === "returned" ? " · 📷 Cần chụp lại" : ""}
              {!e.open ? " · Đã đóng" : ""}
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}

function ExamRunner({ exam, readAloud, onCancel, onDone }) {
  const items = exam.items;
  const [index, setIndex] = useState(0);
  const [answers, setAnswers] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [confirming, setConfirming] = useState(false);
  const startedAt = useRef(new Date().toISOString());
  const item = items[index];
  const value = answers[item.no];
  const missing = items.filter((it) => !answered(it, answers[it.no])).length;

  useSpeakOnShow(spoken(item), readAloud);

  const set = (v) => setAnswers((a) => ({ ...a, [item.no]: v }));

  const submit = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const payload = {};
      for (const it of items) {
        const v = answers[it.no];
        if (v === undefined) continue;
        payload[it.no] = it.type === "dien_so" ? String(v) : it.type === "dien_nhieu" ? v.map((x) => x || null) : v;
      }
      const res = await submitClassExam(exam.id, payload, startedAt.current);
      onDone(res.data);
    } catch (err) {
      setError(kidErrorMessage(err, "Chưa nộp được bài. Em thử lại nhé!"));
    } finally {
      setBusy(false);
      setConfirming(false);
    }
  };

  if (!exam.open) {
    return (
      <div className="kid-empty">
        <p>Bài này đã đóng rồi em nhé.</p>
        <button type="button" className="kid-btn kid-btn--ghost" onClick={onCancel}>⬅ Quay lại</button>
      </div>
    );
  }

  return (
    <div className="kid-ce">
      <div className="kid-ce-top">
        <span className="kid-ce-title">{exam.title}</span>
        <span className="kid-ce-progress">
          Câu {index + 1}/{items.length}
        </span>
      </div>
      <div className="kid-ce-dots" role="tablist" aria-label="Các câu">
        {items.map((it, i) => (
          <button
            key={it.no}
            type="button"
            className={`kid-ce-dot${i === index ? " is-current" : ""}${answered(it, answers[it.no]) ? " is-done" : ""}`}
            onClick={() => setIndex(i)}
            aria-label={`Câu ${i + 1}`}
          >
            {i + 1}
          </button>
        ))}
      </div>

      {exam.passage && <Passage passage={exam.passage} />}

      <div className="kid-drill-card kid-ce-card">
        <div className="kid-ce-q">
          <span className="kid-ce-no">Câu {index + 1}</span>
          <span className="kid-ce-points">({fmt(item.points)} điểm)</span>
          <ListenButton text={spoken(item)} label="Nghe" />
        </div>
        <p className="kid-ce-text">
          <Figures text={item.question} />
        </p>

        {item.type === "mcq" && (
          <div className="kid-ce-options">
            {item.options.map((o, i) => (
              <button
                key={i}
                type="button"
                className={`kid-ce-option${value === i ? " is-picked" : ""}`}
                aria-pressed={value === i}
                onClick={() => {
                  set(i);
                  if (readAloud) speakVietnamese(noPictures(o));
                }}
              >
                <span className="kid-ce-letter">{LETTERS[i]}</span>
                <span>
                  <Figures text={o} />
                </span>
              </button>
            ))}
          </div>
        )}

        {item.type === "dung_sai" && (
          <div className="kid-ce-tf">
            {item.statements.map((s, i) => {
              const v = Array.isArray(value) ? value[i] : null;
              const pick = (b) => {
                const next = Array.isArray(value) ? [...value] : item.statements.map(() => null);
                next[i] = b;
                set(next);
              };
              return (
                <div key={i} className="kid-ce-tf-row">
                  <span className="kid-ce-tf-text">
                    {String.fromCharCode(97 + i)}) <Figures text={s} />
                  </span>
                  <button type="button" className={`kid-ce-tf-btn is-true${v === true ? " is-picked" : ""}`} aria-pressed={v === true} onClick={() => pick(true)}>
                    Đ
                  </button>
                  <button type="button" className={`kid-ce-tf-btn is-false${v === false ? " is-picked" : ""}`} aria-pressed={v === false} onClick={() => pick(false)}>
                    S
                  </button>
                </div>
              );
            })}
          </div>
        )}

        {item.type === "dien_so" && <NumberPad value={value ?? ""} onChange={set} />}
        {item.type === "dien_nhieu" && <FillIn key={item.no} lines={item.statements} value={value} onChange={set} />}
      </div>

      {error && <p className="kid-error" role="alert">{error}</p>}
      <div className="kid-ce-nav">
        <button type="button" className="kid-btn kid-btn--ghost" onClick={() => (index ? setIndex(index - 1) : onCancel())}>
          ⬅ {index ? "Câu trước" : "Thoát"}
        </button>
        {index < items.length - 1 ? (
          <button type="button" className="kid-btn kid-btn--big" onClick={() => setIndex(index + 1)}>
            Câu sau ➡
          </button>
        ) : (
          <button type="button" className="kid-btn kid-btn--big" onClick={() => (missing ? setConfirming(true) : submit())} disabled={busy}>
            {busy ? "Đang nộp…" : "📨 Nộp bài"}
          </button>
        )}
      </div>
      {confirming && (
        <div className="kid-gate-scrim" onClick={() => setConfirming(false)}>
          <div className="kid-gate" role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()}>
            <h2>Em còn {missing} câu chưa làm xong</h2>
            <p>Em muốn làm tiếp hay nộp bài luôn?</p>
            <div className="kid-gate-actions">
              <button type="button" className="kid-btn kid-btn--ghost" onClick={() => setConfirming(false)}>
                Làm tiếp
              </button>
              <button type="button" className="kid-btn kid-btn--big" onClick={submit} disabled={busy}>
                Nộp bài
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function Passage({ passage }) {
  const [open, setOpen] = useState(true);
  return (
    <div className="kid-ce-passage">
      <div className="kid-ce-q">
        <b>📖 {passage.title}</b>
        <ListenButton text={`${passage.title}. ${passage.text}`} label="Nghe bài đọc" />
        <button type="button" className="kid-btn kid-btn--ghost kid-ce-small" onClick={() => setOpen(!open)}>
          {open ? "Thu gọn" : "Xem bài đọc"}
        </button>
      </div>
      {open && <p>{passage.text}</p>}
    </div>
  );
}

function NumberPad({ value, onChange }) {
  const text = String(value);
  const press = (d) => text.length < 4 && onChange(text + d);
  return (
    <div className="kid-ce-number">
      <div className="kid-ce-number-box" aria-live="polite">{text || "?"}</div>
      <div className="kid-pinpad kid-ce-pad">
        {["1", "2", "3", "4", "5", "6", "7", "8", "9"].map((d) => (
          <button key={d} type="button" className="kid-pin-key" onClick={() => press(d)}>
            {d}
          </button>
        ))}
        <span />
        <button type="button" className="kid-pin-key" onClick={() => press("0")}>
          0
        </button>
        <button type="button" className="kid-pin-key kid-pin-key--soft" onClick={() => onChange(text.slice(0, -1))} aria-label="Xóa một số">
          ⌫
        </button>
      </div>
    </div>
  );
}

// Several blanks: tap one, then type its number on the keys, which stay at the bottom of a small screen.
function FillIn({ lines, value, onChange }) {
  const total = blanksIn(lines);
  const values = Array.isArray(value) ? value : Array(total).fill("");
  const [at, setAt] = useState(0);
  const box = useRef(null);
  const next = () => {
    const to = (at + 1) % total;
    setAt(to);
    // it may be under the keys or off the screen (scroll-margin in kids.css leaves room for the keys)
    box.current?.querySelectorAll(".kid-ce-blank")[to]?.scrollIntoView({ block: "nearest" });
  };
  const write = (text) => onChange(values.map((v, i) => (i === at ? text : v)));
  return (
    <div className="kid-ce-fill" ref={box}>
      <FillLines
        lines={lines}
        blank={(n) => (
          <button
            type="button"
            className={`kid-ce-blank${n === at ? " is-current" : ""}`}
            aria-pressed={n === at}
            aria-label={`Ô ${n + 1}: ${values[n] || "chưa điền"}`}
            onClick={() => setAt(n)}
          >
            {values[n] || "?"}
          </button>
        )}
      />
      <div className="kid-ce-keys">
        {["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"].map((d) => (
          <button key={d} type="button" className="kid-ce-key-btn" onClick={() => values[at].length < 4 && write(values[at] + d)}>
            {d}
          </button>
        ))}
        <button type="button" className="kid-ce-key-btn is-soft" onClick={() => write(values[at].slice(0, -1))} aria-label="Xóa một số">
          ⌫
        </button>
        <button type="button" className="kid-ce-key-btn is-next" onClick={next} aria-label="Ô tiếp theo">
          ➡
        </button>
      </div>
    </div>
  );
}

// After the test: what the pupil wrote in each blank, and the right number where it differs.
function FilledLines({ item }) {
  return (
    <FillLines
      lines={item.statements}
      blank={(n) => {
        const given = item.given?.[n] ?? null;
        const right = given === item.answer[n];
        return (
          <span className={`kid-ce-filled ${right ? "is-right" : "is-wrong"}`}>
            {right ? given : <><s>{given ?? "–"}</s> {item.answer[n]}</>}
          </span>
        );
      }}
    />
  );
}

function ExamResult({ result, readAloud, onBack }) {
  const right = result.items.filter((it) => it.correct).length;
  const message = useMemo(() => {
    if (result.score >= 9) return "Tuyệt vời! Em làm bài rất giỏi! 🎉";
    if (result.score >= 7) return "Em làm tốt lắm! Cố thêm chút nữa nhé! 👍";
    if (result.score >= 5) return "Em đã cố gắng! Xem lại các câu sai rồi làm lại nhé! 💪";
    return "Không sao đâu! Em xem lại bài rồi thử lại nhé! 🌱";
  }, [result.score]);
  useSpeakOnShow(`Em được ${fmt(result.score)} điểm. ${message}`, readAloud);

  return (
    <div className="kid-ce">
      <div className="kid-drill-result kid-ce-result">
        <div className="kid-drill-big">{fmt(result.score)}<small>/10</small></div>
        <p className="kid-bubble">{message}</p>
        <p className="kid-muted">
          Em làm đúng {right}/{result.items.length} câu{result.first ? ` · +${right} ⭐` : ""}
        </p>
      </div>
      <ol className="kid-ce-review">
        {result.items.map((it) => (
          <li key={it.no} className={it.correct ? "is-right" : "is-wrong"}>
            <div>
              <b>{it.correct ? "✅" : "❌"} Câu {it.no}.</b> <Figures text={it.question} />
            </div>
            {it.type === "dien_nhieu" && <FilledLines item={it} />}
            {!it.correct && it.type !== "dien_nhieu" && <div className="kid-ce-key">Đáp án: {keyText(it)}</div>}
            {!it.correct && it.explanation && <div className="kid-muted">💡 {it.explanation}</div>}
          </li>
        ))}
      </ol>
      <div className="kid-ce-nav">
        <button type="button" className="kid-btn kid-btn--big" onClick={onBack}>
          Xong
        </button>
      </div>
    </div>
  );
}

function keyText(it) {
  if (it.type === "mcq") return `${LETTERS[it.answer]}. ${noPictures(it.options[it.answer])}`;
  if (it.type === "dien_so") return String(it.answer);
  return it.answer.map((a, i) => `${String.fromCharCode(97 + i)}) ${a ? "Đ" : "S"}`).join("  ");
}
