import { useCallback, useEffect, useState } from "react";
import { celebrate } from "../practice/celebrate";
import { checkWriting, finishWriting, getErrorMessage, listWritingPrompts } from "../../services/api";
import { KidMascot } from "./KidScenery";
import ListenButton from "./ListenButton";

// Viết đoạn văn (app/kids/writing.py): the child writes a paragraph for a task, asks "cô" to look at it as often as
// they like, fixes it themselves and hands it in. The feedback names what to fix (sentence or word) and asks
// questions that help add ideas; it never writes sentences for the child. The draft is kept on this device until it
// is handed in with every check passed; the server stores only which checks passed, not the text.

const MAX_CHARS = 1500;
const draftKey = (id) => `kid-writing:${id}`;
const countSentences = (text) => (text.match(/[^.!?…\n]*[\p{L}][^.!?…\n]*(?:[.!?…]+|$)/gmu) || []).length;

function readDraft(id) {
  try {
    return localStorage.getItem(draftKey(id)) || "";
  } catch {
    return "";
  }
}

function saveDraft(id, text) {
  try {
    if (text) localStorage.setItem(draftKey(id), text);
    else localStorage.removeItem(draftKey(id));
  } catch {
    /* private mode: the draft lives only on screen */
  }
}

export default function KidWriting({ onStar }) {
  const [prompts, setPrompts] = useState(null);
  const [error, setError] = useState("");
  const [prompt, setPrompt] = useState(null);
  const [result, setResult] = useState(null);

  const load = useCallback(() => {
    listWritingPrompts()
      .then(({ data }) => setPrompts(data))
      .catch((err) => setError(getErrorMessage(err, "Chưa tải được đề bài.")));
  }, []);
  useEffect(load, [load]);

  const open = (p) => {
    setError("");
    setResult(null);
    setPrompt(p);
  };

  const done = (data, text) => {
    if (data.star) {
      saveDraft(prompt.id, "");
      celebrate(true);
      onStar?.();
    }
    setResult({ ...data, prompt, text });
    setPrompt(null);
    load();
  };

  if (prompt) return <Writer prompt={prompt} onDone={done} onQuit={() => setPrompt(null)} />;

  const suggested = prompts && (prompts.find((p) => p.last_passed == null) || prompts[0]);
  return (
    <div className="kid-drill">
      {error && (
        <p className="note note--err" role="alert">
          {error}
        </p>
      )}
      {result ? (
        <Result
          result={result}
          onEdit={() => open(result.prompt)}
          onNext={() => setResult(null)}
        />
      ) : (
        <div className="kid-review-empty">
          <KidMascot size="md" mood="happy" />
          <p className="kid-bubble">
            {prompts && prompts.length === 0
              ? "Phần viết đoạn văn em sẽ học từ lớp 2. Bây giờ em luyện Chính tả và Đọc hiểu nhé! ✍️"
              : "Mình cùng tập viết đoạn văn nhé! ✍️ Em tự viết, cô sẽ đọc và chỉ cho em chỗ cần sửa, rồi hỏi em vài câu để em nghĩ thêm ý hay."}
          </p>
        </div>
      )}
      {!result && suggested && (
        <>
          <button type="button" className="kid-btn kid-btn--answer kid-sp-mix" onClick={() => open(suggested)}>
            ✍️ {suggested.title} (nên chọn)
          </button>
          <div className="kid-deck-list">
            {prompts.map((p) => (
              <button key={p.id} type="button" className="kid-deck" onClick={() => open(p)}>
                <span className="kid-deck-title">{p.title}</span>
                <span className="kid-deck-sub">
                  Lớp {p.grade} ·{" "}
                  {p.last_passed != null
                    ? `${p.last_passed === p.checks ? "🌟" : "✅"} Lần trước đạt ${p.last_passed}/${p.checks}`
                    : readDraft(p.id)
                      ? "✏️ Đang viết dở"
                      : "Chưa viết"}
                </span>
              </button>
            ))}
          </div>
        </>
      )}
      {!result && prompts === null && !error && <p className="kid-muted">Đang tải…</p>}
    </div>
  );
}

function Writer({ prompt, onDone, onQuit }) {
  const [text, setText] = useState(() => readDraft(prompt.id));
  const [showIdeas, setShowIdeas] = useState(false);
  const [feedback, setFeedback] = useState(null); // {..., text: the text it is about}
  const [fixed, setFixed] = useState(0); // issues fixed since the previous look
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const sentences = countSentences(text);
  const empty = !text.trim();

  const edit = (value) => {
    setText(value);
    saveDraft(prompt.id, value);
  };

  const issuesOf = (fb) => fb.checks.reduce((n, c) => n + (c.ok ? 0 : c.notes.length), 0);

  const check = () => {
    setBusy("check");
    setError("");
    checkWriting(prompt.id, text)
      .then(({ data }) => {
        setFixed(feedback && feedback.checks.length && data.checks.length ? issuesOf(feedback) - issuesOf(data) : 0);
        setFeedback({ ...data, text });
      })
      .catch((err) => setError(getErrorMessage(err, "Cô chưa đọc được bài, em thử lại nhé.")))
      .finally(() => setBusy(""));
  };

  const finish = () => {
    setBusy("done");
    setError("");
    finishWriting(prompt.id, text)
      .then(({ data }) => onDone(data, text))
      .catch((err) => {
        setError(getErrorMessage(err, "Chưa nộp được bài, em thử lại nhé."));
        setBusy("");
      });
  };

  const stale = feedback && feedback.text !== text;
  return (
    <div className="kid-drill kid-drill--live kid-rd kid-wr">
      <div className="kid-drill-top">
        <span className="kid-drill-title">✍️ {prompt.title}</span>
        <span>Lớp {prompt.grade}</span>
      </div>
      <section className="kid-rd-passage">
        <p className="kid-rd-ask">📝 {prompt.task}</p>
        <div className="kid-wr-row">
          <button type="button" className="kid-btn kid-btn--ghost kid-rd-listen" onClick={() => setShowIdeas((s) => !s)}>
            {showIdeas ? "🙈 Ẩn gợi ý" : "💡 Gợi ý ý để viết"}
          </button>
          <ListenButton text={prompt.task} label="Nghe đề bài" />
        </div>
        {showIdeas && (
          <ul className="kid-wr-ideas">
            {prompt.ideas.map((q) => (
              <li key={q}>{q}</li>
            ))}
          </ul>
        )}
      </section>

      <section className="kid-rd-question">
        <label className="kid-wr-label" htmlFor="kid-wr-text">
          Bài viết của em
        </label>
        <textarea
          id="kid-wr-text"
          className="kid-wr-text"
          lang="vi"
          rows={8}
          spellCheck={false}
          maxLength={MAX_CHARS}
          value={text}
          onChange={(e) => edit(e.target.value)}
          placeholder="Em viết đoạn văn ở đây nhé…"
        />
        <p className={`kid-wr-count${sentences >= prompt.min_sentences ? " is-ok" : ""}`}>
          Em đã viết <b>{sentences}</b> câu · đề bài cần {prompt.min_sentences}–{prompt.max_sentences} câu
        </p>
        <div className="kid-wr-row">
          <button type="button" className="kid-btn kid-btn--answer" onClick={check} disabled={empty || !!busy}>
            {busy === "check" ? "Cô đang đọc…" : feedback ? "👀 Nhờ cô xem lại" : "👀 Nhờ cô xem bài"}
          </button>
          <ListenButton text={text} label="Nghe lại bài của em" disabled={empty} />
        </div>
        {error && (
          <p className="note note--err" role="alert">
            {error}
          </p>
        )}
      </section>

      {feedback && <Feedback feedback={feedback} fixed={fixed} stale={stale} />}

      <div className="kid-drill-actions">
        <button type="button" className="kid-btn kid-btn--answer" onClick={finish} disabled={empty || !!busy}>
          {busy === "done" ? "Đang nộp…" : "✅ Em viết xong rồi"}
        </button>
        <button type="button" className="kid-btn kid-btn--ghost" onClick={onQuit}>
          ↩ Chọn đề khác
        </button>
      </div>
      <p className="kid-muted">💾 Bài viết dở được giữ lại trên máy này, lần sau em viết tiếp nhé.</p>
    </div>
  );
}

function Checklist({ checks }) {
  return (
    <ul className="kid-wr-checks">
      {checks.map((c) => (
        <li key={c.code} className={c.ok ? "is-ok" : "is-todo"}>
          <span className="kid-wr-check-title">
            {c.ok ? "✅" : "✏️"} {c.title}
          </span>
          {!c.ok && (
            <>
              <ul className="kid-wr-notes">
                {c.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
              <p className="kid-sp-rule">💡 {c.tip}</p>
            </>
          )}
        </li>
      ))}
    </ul>
  );
}

function Feedback({ feedback, fixed, stale }) {
  return (
    <section className="kid-rd-question kid-wr-feedback" role="status">
      {feedback.safety && <p className="kid-bubble kid-wr-safety">{feedback.safety}</p>}
      {stale && <p className="kid-muted">✏️ Em đã sửa bài. Bấm “Nhờ cô xem lại” để cô đọc bài mới nhé.</p>}
      {fixed > 0 && <p className="kid-sp-feedback is-right">👏 Giỏi quá! Em đã tự sửa được {fixed} chỗ.</p>}
      {feedback.praise && (
        <div className="kid-review-empty">
          <KidMascot size="sm" mood="cheer" />
          <p className="kid-bubble">🌟 {feedback.praise}</p>
        </div>
      )}
      {feedback.checks.length > 0 && (
        <>
          <h3 className="kid-wr-h">
            Em đạt {feedback.passed}/{feedback.checks.length} tiêu chí
          </h3>
          <Checklist checks={feedback.checks} />
        </>
      )}
      {feedback.questions.length > 0 && (
        <>
          <h3 className="kid-wr-h">🤔 Em thử trả lời các câu hỏi này để viết thêm ý nhé</h3>
          <ul className="kid-wr-ideas">
            {feedback.questions.map((q) => (
              <li key={q}>{q}</li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function Result({ result, onEdit, onNext }) {
  if (result.safety) {
    return (
      <div className="kid-drill-result">
        <p className="kid-bubble kid-wr-safety">{result.safety}</p>
        <div className="kid-drill-actions">
          <button type="button" className="kid-btn kid-btn--answer" onClick={onNext} autoFocus>
            📋 Chọn đề khác
          </button>
        </div>
      </div>
    );
  }
  return (
    <div className="kid-drill-result">
      <div className="kid-review-empty">
        <KidMascot size="md" mood={result.star ? "cheer" : "happy"} />
        <p className="kid-bubble">{result.message}</p>
      </div>
      <p className="kid-drill-big">
        <b>{result.passed}</b> / {result.total} tiêu chí · {result.prompt.title}
      </p>
      <section className="kid-drill-list">
        <Checklist checks={result.checks} />
      </section>
      <div className="kid-drill-actions">
        {!result.star && (
          <button type="button" className="kid-btn kid-btn--answer" onClick={onEdit} autoFocus>
            ✏️ Sửa tiếp bài này
          </button>
        )}
        <button
          type="button"
          className={`kid-btn ${result.star ? "kid-btn--answer" : "kid-btn--ghost"}`}
          onClick={onNext}
          autoFocus={result.star}
        >
          📋 Viết đề khác
        </button>
      </div>
    </div>
  );
}
