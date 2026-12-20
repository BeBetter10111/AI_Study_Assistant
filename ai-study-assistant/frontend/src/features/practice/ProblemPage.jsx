import { useCallback, useEffect, useRef, useState } from "react";
import Icon from "../../components/Icons";
import Markdown from "../../components/Markdown";
import { getErrorMessage } from "../../services/api";
import {
  getProblem,
  getSubmission,
  listMySubmissions,
  onPracticeEvent,
  requestHint,
  submitCode,
} from "../../services/practice";
import CodeEditor from "./CodeEditor";
import { celebrate } from "./celebrate";
import { DifficultyBadge, VerdictBadge } from "./common";
import { LEVEL_TEXT, TAG_TEXT, verdictText, verdictTone } from "./labels";
import "./practice.css";

import { useT } from "../../i18n/useT";
const TEMPLATE = `import sys


def main():
    data = sys.stdin.read().split()
    # Write your solution here


main()
`;
const HINT_NAMES = { 1: "Approach", 2: "Location", 3: "Counterexample" };
const POLL_MS = 1200;
const POLL_LIMIT_MS = 120000;

const draftKey = (slug) => `practice-draft:${slug}`;
const readDraft = (slug) => {
  try {
    return localStorage.getItem(draftKey(slug));
  } catch {
    return null;
  }
};
const writeDraft = (slug, code) => {
  try {
    localStorage.setItem(draftKey(slug), code);
  } catch {
    /* storage unavailable: drafts just are not remembered */
  }
};

function CopyButton({ text }) {
  const t = useT();
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      className="icon-btn icon-btn--sm"
      title={t("Copy")}
      aria-label={t("Copy")}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setDone(true);
          setTimeout(() => setDone(false), 1200);
        } catch {
          /* clipboard blocked */
        }
      }}
    >
      <Icon name={done ? "check" : "copy"} size={14} />
    </button>
  );
}

function IoBlock({ label, text }) {
  return (
    <div className="io">
      <div className="io-head">
        <span>{label}</span>
        <CopyButton text={text} />
      </div>
      <pre className="io-body">{text || " "}</pre>
    </div>
  );
}

function Statement({ problem }) {
  const t = useT();
  return (
    <section className="pp-statement card">
      <div className="card-pad">
        <Markdown text={problem.statement_md} />
        {problem.input_format && (
          <>
            <h3 className="pp-h">{t("Input")}</h3>
            <Markdown text={problem.input_format} />
          </>
        )}
        {problem.output_format && (
          <>
            <h3 className="pp-h">{t("Output")}</h3>
            <Markdown text={problem.output_format} />
          </>
        )}
        {problem.constraints_md && (
          <>
            <h3 className="pp-h">{t("Constraints")}</h3>
            <Markdown text={problem.constraints_md} />
          </>
        )}
        {problem.samples.map((s, i) => (
          <div key={i} className="sample">
            <h3 className="pp-h">{t("Example")} {problem.samples.length > 1 ? i + 1 : ""}</h3>
            <div className="sample-grid">
              <IoBlock label={t("Input")} text={s.input} />
              <IoBlock label={t("Output")} text={s.output} />
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

function TestStrip({ tests }) {
  const t = useT();
  const [open, setOpen] = useState(null);
  if (!tests?.length) return null;
  const opened = tests.find((tp) => tp.idx === open);
  return (
    <div className="tests">
      <div className="test-chips">
        {tests.map((tp) => (
          <button
            key={tp.idx}
            type="button"
            className={`test-chip test-chip--${verdictTone(tp.verdict) || "muted"}`}
            title={`${t("Test")} ${tp.idx} · ${t(TAG_TEXT[tp.tag] || tp.tag)} · ${t(verdictText(tp.verdict))} · ${tp.time_ms} ms`}
            aria-pressed={open === tp.idx}
            onClick={() => setOpen(open === tp.idx ? null : tp.idx)}
          >
            {tp.verdict === "AC" ? <Icon name="check" size={12} /> : tp.verdict}
            <span className="test-chip-idx">{tp.idx}</span>
          </button>
        ))}
      </div>
      {opened && (
        <div className="test-detail">
          <div className="test-detail-head">
            {t("Test")} {opened.idx} · {t(TAG_TEXT[opened.tag] || opened.tag)} · {t(verdictText(opened.verdict))} · {opened.time_ms} ms
            {opened.memory_kb ? ` · ${(opened.memory_kb / 1024).toFixed(1)} MB` : ""}
          </div>
          {opened.is_sample ? (
            <div className="sample-grid sample-grid--3">
              <IoBlock label={t("Input")} text={opened.input} />
              <IoBlock label={t("Expected output")} text={opened.expected} />
              <IoBlock label={t("Your code printed")} text={opened.output} />
              {opened.stderr && <IoBlock label={t("Error")} text={opened.stderr} />}
            </div>
          ) : (
            <p className="field-hint">{t("This is a hidden test — its data isn't shown. Use hints to learn more.")}</p>
          )}
        </div>
      )}
    </div>
  );
}

// What the RL agent concluded from this submission (level up / down / unchanged).
function LevelNote({ change }) {
  const t = useT();
  if (!change) return null;
  if (!change.changed) {
    return change.signal === "solved" ? <span>{t("Level stays at {level}.", { level: t(LEVEL_TEXT[change.after]) })}</span> : null;
  }
  return change.signal === "solved" ? (
    <span className="level-up"><Icon name="sparkle" size={14} /> {t("Level up to {level}: the next suggested problem will be harder.", { level: t(LEVEL_TEXT[change.after]) })}</span>
  ) : (
    <span>
      {t("The system will suggest easier problems ({before} → {after}) to help you consolidate.", {
        before: t(LEVEL_TEXT[change.before]),
        after: t(LEVEL_TEXT[change.after]),
      })}
    </span>
  );
}

function RewardCard({ reward }) {
  const t = useT();
  if (!reward) return null;
  if (!reward.first_solve) {
    const reason =
      reward.blocked === "unpublished"
        ? t("Draft problem — doesn't count toward your streak or level.")
        : t("You've already solved this problem.");
    return <div className="reward reward--muted">{reason}</div>;
  }
  return (
    <div className="reward">
      <div className="reward-main">
        {reward.streak && (
          <span className="reward-streak"><Icon name="flame" size={20} /> {t("{n}-day streak", { n: reward.streak.current })}</span>
        )}
      </div>
      <div className="reward-notes">
        {reward.hints_used > 0 && <span>{t("{n} hint level(s) used.", { n: reward.hints_used })}</span>}
        <LevelNote change={reward.level} />
      </div>
      {reward.badges?.length > 0 && (
        <div className="reward-badges">
          {reward.badges.map((b) => (
            <span key={b.code} className="badge-pill"><Icon name="trophy" size={14} /> {b.name}</span>
          ))}
        </div>
      )}
    </div>
  );
}

function HintPanel({ submission, problem, onUnlocked }) {
  const t = useT();
  const [steps, setSteps] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const abortRef = useRef(null);
  useEffect(() => () => abortRef.current?.abort(), []);

  const level = submission.next_hint_level;
  const open = async () => {
    if (!level || busy) return;
    setBusy(true);
    setError(null);
    setSteps([]);
    abortRef.current = new AbortController();
    try {
      let gotResult = false;
      await requestHint(
        submission.id,
        level,
        (ev) => {
          if (ev.type === "step") {
            setSteps((prev) => {
              const i = prev.findIndex((s) => s.id === ev.id);
              return i === -1 ? [...prev, ev] : prev.map((s, j) => (j === i ? ev : s));
            });
          } else if (ev.type === "result") {
            gotResult = true;
          } else if (ev.type === "error") {
            setError(ev.detail);
          }
        },
        { signal: abortRef.current.signal }
      );
      if (gotResult) await onUnlocked();
    } catch (err) {
      if (err.name !== "AbortError") setError(err.message);
    } finally {
      setBusy(false);
      setSteps([]);
    }
  };

  const cost = problem.solved
    ? t("You've solved this problem, so hints don't affect your level assessment.")
    : level === 3
      ? t("Level 3 gives you an input that breaks your code — trace through it by hand.")
      : t("Levels 1–2 also quote from your uploaded documents when relevant. The number of hints used is factored into the AI's level assessment.");

  return (
    <div className="hints">
      {submission.diagnosis?.headline && (
        <div className="diagnosis">
          <Icon name="alert" size={16} />
          <div>
            <div className="diagnosis-head">{submission.diagnosis.headline}</div>
            {Object.keys(submission.diagnosis.failed_tags || {}).length > 0 && (
              <div className="diagnosis-tags">
                {t("Wrong at:")}{" "}
                {Object.entries(submission.diagnosis.failed_tags).map(([tag, n]) => (
                  <span key={tag} className="tag">{t("{n} test {tag}", { n, tag: t(TAG_TEXT[tag] || tag) })}</span>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {submission.hints.map((h) => (
        <div key={h.level} className="hint">
          <div className="hint-head">
            <Icon name="bulb" size={16} /> {t("Hint level")} {h.level} · {h.name}
            {h.source === "llm" && <span className="hint-src">{t("AI-phrased")}</span>}
          </div>
          <Markdown text={h.content} className="hint-body" />
        </div>
      ))}

      {busy && (
        <ul className="steps">
          {steps.map((s) => (
            <li key={s.id} className="step">
              {s.status === "done" ? <Icon name="check" size={14} /> : <span className="spinner" />}
              <span>{s.label}{s.detail ? <span className="step-detail"> — {s.detail}</span> : null}</span>
            </li>
          ))}
          {steps.length === 0 && <li className="step"><span className="spinner" /> {t("Preparing hint…")}</li>}
        </ul>
      )}
      {error && <div className="note note--err">{error}</div>}

      {level && !busy && (
        <div className="hint-cta">
          <button type="button" className="btn" onClick={open}>
            <Icon name="bulb" size={16} /> {t("Open hint level")} {level}: {HINT_NAMES[level]}
          </button>
          <span className="field-hint">{cost}</span>
        </div>
      )}
    </div>
  );
}

function SubmissionPanel({ submission, problem, onUnlocked }) {
  const t = useT();
  if (!submission) return null;
  const pending = submission.status === "queued" || submission.status === "running";
  return (
    <div className="card card-pad result" aria-live="polite">
      {pending ? (
        <div className="result-pending">
          <span className="spinner" /> {submission.status === "queued" ? t("Waiting to be judged…") : t("Running tests…")}
        </div>
      ) : (
        <>
          <div className={`result-head result-head--${verdictTone(submission.verdict)}`}>
            <VerdictBadge verdict={submission.verdict} />
            <span className="verdict-score">{submission.passed}/{submission.total} test</span>
            {submission.time_ms != null && <span className="result-meta">{submission.time_ms} ms</span>}
            {submission.memory_kb ? <span className="result-meta">{(submission.memory_kb / 1024).toFixed(1)} MB</span> : null}
          </div>
          {submission.verdict === "CE" && (
            <pre className="io-body io-body--err">
              {submission.compile_message}
            </pre>
          )}
          <TestStrip tests={submission.tests} />
          {submission.verdict === "AC" && <RewardCard reward={submission.reward} />}
          {submission.verdict !== "AC" && submission.reward?.level?.changed && (
            <div className="reward reward--muted"><LevelNote change={submission.reward.level} /></div>
          )}
          {submission.verdict === "SE" && (
            <div className="note">{submission.diagnosis?.headline || t("The judge hit a problem; this submission doesn't count.")}</div>
          )}
          {submission.verdict !== "AC" && submission.verdict !== "SE" && (
            <HintPanel submission={submission} problem={problem} onUnlocked={onUnlocked} />
          )}
        </>
      )}
    </div>
  );
}

export default function ProblemPage({ slug, onBack, onStatsChanged }) {
  const t = useT();
  const [problem, setProblem] = useState(null);
  const [error, setError] = useState(null);
  const [code, setCode] = useState("");
  const [submission, setSubmission] = useState(null);
  const [submitError, setSubmitError] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [history, setHistory] = useState([]);
  const pollRef = useRef(null);
  const watchingRef = useRef(null);

  const loadProblem = useCallback(async () => {
    const res = await getProblem(slug);
    setProblem(res.data);
    return res.data;
  }, [slug]);

  const loadHistory = useCallback(() => {
    listMySubmissions(slug).then((res) => setHistory(res.data)).catch(() => {});
  }, [slug]);

  useEffect(() => {
    let cancelled = false;
    setProblem(null);
    setSubmission(null);
    setError(null);
    getProblem(slug)
      .then((res) => {
        if (cancelled) return;
        setProblem(res.data);
        setCode(readDraft(slug) ?? res.data.last_code ?? TEMPLATE);
      })
      .catch((err) => !cancelled && setError(getErrorMessage(err, t("Couldn't open this problem."))));
    loadHistory();
    return () => {
      cancelled = true;
    };
  }, [slug, loadHistory, t]);

  const stopWatching = () => {
    clearTimeout(pollRef.current);
    watchingRef.current = null;
  };
  useEffect(() => stopWatching, []);

  const finished = useCallback(
    async (data) => {
      loadHistory();
      if (data.verdict === "AC" && data.reward?.first_solve) {
        celebrate(Boolean(data.reward.bonus || data.reward.badges?.length));
      }
      if (data.verdict === "AC") {
        await loadProblem().catch(() => {});
        onStatsChanged?.();
      }
    },
    [loadHistory, loadProblem, onStatsChanged]
  );

  const refresh = useCallback(
    async (id) => {
      const res = await getSubmission(id);
      if (watchingRef.current !== id && submission?.id !== id) return res.data;
      setSubmission(res.data);
      if ((res.data.status === "done" || res.data.status === "error") && watchingRef.current === id) {
        stopWatching(); // before awaiting: the socket and the poller may both see the verdict, celebrate once
        await finished(res.data);
      }
      return res.data;
    },
    [finished, submission?.id]
  );

  // Live verdicts over WebSocket; polling below is the fallback when the socket is unavailable.
  useEffect(
    () =>
      onPracticeEvent((ev) => {
        if (ev.type === "submission" && ev.submission_id === watchingRef.current) refresh(ev.submission_id).catch(() => {});
      }),
    [refresh]
  );

  const watch = (id) => {
    watchingRef.current = id;
    const started = Date.now();
    const tick = async () => {
      if (watchingRef.current !== id) return;
      try {
        const data = await refresh(id);
        if (data.status === "done" || data.status === "error") return;
      } catch {
        /* transient error: keep polling */
      }
      if (Date.now() - started < POLL_LIMIT_MS) pollRef.current = setTimeout(tick, POLL_MS);
    };
    pollRef.current = setTimeout(tick, 400);
  };

  const handleSubmit = async () => {
    if (submitting || !code.trim()) return;
    setSubmitting(true);
    setSubmitError(null);
    stopWatching();
    try {
      const res = await submitCode(slug, code);
      setSubmission({ id: res.data.submission_id, status: res.data.status, tests: [], hints: [] });
      watch(res.data.submission_id);
    } catch (err) {
      setSubmitError(getErrorMessage(err, t("Couldn't submit.")));
    } finally {
      setSubmitting(false);
    }
  };

  const openPast = async (id) => {
    stopWatching();
    try {
      const res = await getSubmission(id);
      setSubmission(res.data);
    } catch (err) {
      setSubmitError(getErrorMessage(err, t("Couldn't open the submission.")));
    }
  };

  const onCodeChange = (value) => {
    setCode(value);
    writeDraft(slug, value);
  };

  if (error) {
    return (
      <div className="page">
        <button type="button" className="btn" onClick={onBack}><Icon name="back" size={16} /> {t("Problem list")}</button>
        <div className="note note--err" style={{ marginTop: 16 }}>{error}</div>
      </div>
    );
  }
  if (!problem) return <div className="page"><p className="page-sub"><span className="spinner" /> {t("Loading problem…")}</p></div>;

  const pending = submission && (submission.status === "queued" || submission.status === "running");
  return (
    <div className="problem-page">
      <div className="pp-head">
        <button type="button" className="icon-btn" onClick={onBack} aria-label={t("Back to problem list")} title={t("Problem list")}>
          <Icon name="back" />
        </button>
        <div className="pp-title-wrap">
          <h1 className="pp-title">{problem.title}</h1>
          <div className="pp-meta">
            <DifficultyBadge value={problem.difficulty} />
            {problem.status !== "published" && <span className="badge">{t("Draft")}</span>}
            {problem.solved && <span className="badge badge--ok"><Icon name="check" size={12} /> {t("Solved")}</span>}
            <span>{problem.time_limit_ms / 1000}s · {problem.memory_mb} MB</span>
            {problem.level && problem.difficulty !== problem.level && (
              <span title={t("Your current level, assessed by the AI assistant")}>
                {t("Your level:")} {t(LEVEL_TEXT[problem.level])}
              </span>
            )}
          </div>
        </div>
      </div>

      <div className="pp-grid">
        <Statement problem={problem} />
        <section className="pp-work">
          <div className="card editor-card">
            <div className="editor-bar">
              <span className="editor-lang"><Icon name="code" size={15} /> {t("Python 3")}</span>
              <div className="editor-actions">
                <button
                  type="button"
                  className="btn btn--sm"
                  onClick={() => onCodeChange(TEMPLATE)}
                  title={t("Clear your code and restart from the template")}
                >
                  <Icon name="refresh" size={14} /> {t("Template")}
                </button>
                <button type="button" className="btn btn--primary btn--sm" onClick={handleSubmit} disabled={submitting || pending}>
                  {submitting || pending ? <span className="spinner" /> : <Icon name="play" size={14} />} {t("Submit")}
                </button>
              </div>
            </div>
            <CodeEditor value={code} onChange={onCodeChange} onSubmit={handleSubmit} />
            <div className="editor-foot">{t("Ctrl/⌘ + Enter to submit · Read from stdin, print to stdout · Standard library only")}</div>
          </div>
          {submitError && <div className="note note--err">{submitError}</div>}
          <SubmissionPanel
            submission={submission}
            problem={problem}
            onUnlocked={async () => {
              await refresh(submission.id);
              await loadProblem().catch(() => {});
            }}
          />
          {history.length > 0 && (
            <details className="history">
              <summary>{t("Submission history (")}{history.length})</summary>
              <ul>
                {history.map((h) => (
                  <li key={h.id}>
                    <button type="button" className="history-row" onClick={() => openPast(h.id)} aria-pressed={submission?.id === h.id}>
                      <VerdictBadge verdict={h.verdict || (h.status === "error" ? "SE" : null)} />
                      {!h.verdict && h.status !== "error" && <span className="badge">{t("Judging")}</span>}
                      <span>{h.passed}/{h.total}</span>
                      <span className="history-time">{h.created_at ? new Date(h.created_at).toLocaleString("en-US") : ""}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </section>
      </div>
    </div>
  );
}
