import { useCallback, useEffect, useState } from "react";
import Icon from "../../components/Icons";
import Markdown from "../../components/Markdown";
import { getErrorMessage } from "../../services/api";
import {
  adminGenerate,
  adminGetProblem,
  adminJobs,
  adminListProblems,
  adminUpdateProblem,
} from "../../services/practice";
import { DifficultyBadge } from "../practice/common";
import { TAG_TEXT } from "../practice/labels";
import "../practice/practice.css";

import { useT } from "../../i18n/useT";
import { msg } from "../../i18n/language";
const TABS = [
  { key: "draft", label: msg("Drafts pending review") },
  { key: "published", label: msg("Published") },
  { key: "rejected", label: msg("Rejected") },
  { key: "generate", label: msg("Generate with AI") },
];
const AGENT_LABEL = {
  author: msg("Author"), reference: msg("Reference solution"), test_designer: msg("Test design"), sandbox: msg("Sandbox"),
  independent_solver: msg("Independent solver"), cross_check: msg("Cross-check"), arbiter: msg("Arbiter"), reviewer: msg("Reviewer"),
  validator: msg("Final validation"),
};
const JOB_STATUS = { queued: msg("Queued"), running: msg("Running"), succeeded: msg("Done"), failed: msg("Failed") };

function PipelineLog({ entries }) {
  const t = useT();
  if (!entries?.length) return null;
  return (
    <ol className="agent-log">
      {entries.map((e, i) => (
        <li key={i} className={`agent-log-item is-${e.status}`}>
          <span className="agent-name">{t(AGENT_LABEL[e.agent] || e.agent)}</span>
          <span className="agent-status">{e.status}{e.decision ? ` · ${e.decision}` : ""}{e.ms != null ? ` · ${(e.ms / 1000).toFixed(1)}s` : ""}</span>
          {e.note && <span className="agent-note">{e.note}</span>}
        </li>
      ))}
    </ol>
  );
}

function ProblemEditor({ id, onChanged, onTry }) {
  const t = useT();
  const [problem, setProblem] = useState(null);
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);
  const [preview, setPreview] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setProblem(null);
    setMessage(null);
    adminGetProblem(id)
      .then((res) => {
        if (cancelled) return;
        setProblem(res.data);
        setForm({
          title: res.data.title, difficulty: res.data.difficulty, time_limit_ms: res.data.time_limit_ms,
          memory_mb: res.data.memory_mb, topics: res.data.topics.join(", "), statement_md: res.data.statement_md,
          input_format: res.data.input_format, output_format: res.data.output_format,
          constraints_md: res.data.constraints_md,
        });
      })
      .catch((err) => !cancelled && setMessage({ tone: "err", text: getErrorMessage(err, t("Couldn't load the problem.")) }));
    return () => {
      cancelled = true;
    };
  }, [id, t]);

  if (!problem || !form) return message ? <div className={`note note--${message.tone}`}>{message.text}</div> : <p className="page-sub"><span className="spinner" /> {t("Loading…")}</p>;

  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));
  const save = async (status) => {
    setBusy(true);
    setMessage(null);
    try {
      await adminUpdateProblem(id, {
        ...form,
        time_limit_ms: Number(form.time_limit_ms),
        memory_mb: Number(form.memory_mb),
        topics: form.topics.split(",").map((tp) => tp.trim()).filter(Boolean), ...(status ? { status } : {}),
      });
      setProblem((p) => ({ ...p, ...(status ? { status } : {}) }));
      setMessage({ tone: "ok", text: status === "published" ? t("Published.") : status === "rejected" ? t("Problem rejected.") : t("Saved.") });
      onChanged();
    } catch (err) {
      setMessage({ tone: "err", text: getErrorMessage(err, t("Couldn't save.")) });
    } finally {
      setBusy(false);
    }
  };

  const review = problem.review || {};
  const reviewer = review.reviewer;
  return (
    <div className="admin-detail">
      <div className="admin-detail-head">
        <div>
          <div className="card-title">{problem.title}</div>
          <div className="card-sub">{problem.slug} · {problem.source === "ai" ? t("AI-authored") : t("Handwritten")} · {t("{n} test", { n: problem.tests.length })}</div>
        </div>
        <button type="button" className="btn btn--sm" onClick={() => onTry(problem.slug)}><Icon name="play" size={14} /> {t("Try it")}</button>
      </div>

      {problem.source === "ai" && (reviewer || review.agreement) && (
        <div className={`note ${reviewer?.approve ? "note--ok" : ""}`}>
          <strong>{t("AI review:")}</strong> {reviewer?.approve ? t("recommend approval") : t("needs another look")} · {t("clarity {n}/5", { n: reviewer?.clarity })}
          {reviewer && !reviewer.difficulty_ok && t(" · difficulty should be \"{level}\"", { level: reviewer.suggested_difficulty })}
          {review.agreement && t(" · independent solution matches {agree}/{total} test", { agree: review.agreement.agree, total: review.agreement.total })}
          {review.agreement?.ambiguous && t(" · ⚠ problem may be ambiguous")}
          {reviewer?.issues?.length > 0 && (
            <ul className="issue-list">{reviewer.issues.map((it, i) => <li key={i}>{it}</li>)}</ul>
          )}
          {review.warnings?.length > 0 && <div className="field-hint">{review.warnings.join("; ")}</div>}
        </div>
      )}

      <div className="form-grid admin-form">
        <label className="field"><span className="label">{t("Title")}</span><input className="input" value={form.title} onChange={set("title")} /></label>
        <label className="field"><span className="label">{t("Difficulty")}</span>
          <select className="input" value={form.difficulty} onChange={set("difficulty")}>
            <option value="easy">{t("Easy")}</option><option value="medium">{t("Medium")}</option><option value="hard">{t("Hard")}</option>
          </select>
        </label>
        <label className="field"><span className="label">{t("Time limit (ms)")}</span><input className="input" type="number" min="100" max="10000" value={form.time_limit_ms} onChange={set("time_limit_ms")} /></label>
        <label className="field"><span className="label">{t("Memory (MB)")}</span><input className="input" type="number" min="32" max="1024" value={form.memory_mb} onChange={set("memory_mb")} /></label>
        <label className="field field--wide"><span className="label">{t("Topics (comma-separated)")}</span><input className="input" value={form.topics} onChange={set("topics")} /></label>
      </div>

      <div className="field">
        <span className="label">
          {t("Problem statement")} <button type="button" className="sb-link" onClick={() => setPreview((v) => !v)}>{preview ? "Edit" : "Preview"}</button>
        </span>
        {preview ? <div className="card card-pad"><Markdown text={form.statement_md} /></div>
          : <textarea className="input admin-textarea" rows={8} value={form.statement_md} onChange={set("statement_md")} />}
      </div>
      <div className="form-grid admin-form">
        <label className="field"><span className="label">{t("Input")}</span><textarea className="input" rows={3} value={form.input_format} onChange={set("input_format")} /></label>
        <label className="field"><span className="label">{t("Output")}</span><textarea className="input" rows={3} value={form.output_format} onChange={set("output_format")} /></label>
        <label className="field field--wide"><span className="label">{t("Constraints")}</span><textarea className="input" rows={2} value={form.constraints_md} onChange={set("constraints_md")} /></label>
      </div>

      <details className="admin-block" open>
        <summary>{t("Test (")}{problem.tests.length}) — answers are generated by running the reference solution in the sandbox</summary>
        <table className="coin-table test-table">
          <thead><tr><th>#</th><th>{t("Type")}</th><th>{t("Input")}</th><th>{t("Answer")}</th></tr></thead>
          <tbody>
            {problem.tests.map((tp) => (
              <tr key={tp.idx}>
                <td>{tp.idx}</td>
                <td>{tp.is_sample ? <span className="badge badge--ok">{t("sample")}</span> : t(TAG_TEXT[tp.tag] || tp.tag)}</td>
                <td><pre className="cell-pre">{tp.input.length > 160 ? `${tp.input.slice(0, 160)}… (${tp.input_chars} chars)` : tp.input}</pre></td>
                <td><pre className="cell-pre">{tp.expected.length > 80 ? `${tp.expected.slice(0, 80)}…` : tp.expected}</pre></td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
      <details className="admin-block">
        <summary>{t("Reference solution")}{review.approach ? ` — ${review.approach}` : ""}</summary>
        <pre className="md-pre">{problem.reference_solution}</pre>
      </details>
      {problem.generator_code && (
        <details className="admin-block">
          <summary>{t("Generator (random test generation, counterexample search)")}</summary>
          <pre className="md-pre">{problem.generator_code}</pre>
        </details>
      )}
      {review.pipeline && (
        <details className="admin-block">
          <summary>{t("Multi-agent pipeline log")}</summary>
          <PipelineLog entries={review.pipeline} />
        </details>
      )}

      {message && <div className={`note note--${message.tone}`}>{message.text}</div>}
      <div className="actions">
        <button type="button" className="btn" disabled={busy} onClick={() => save()}>{t("Save changes")}</button>
        {problem.status !== "published" && (
          <button type="button" className="btn btn--primary" disabled={busy} onClick={() => save("published")}>
            <Icon name="check" size={16} /> {t("Publish")}
          </button>
        )}
        {problem.status !== "rejected" && (
          <button type="button" className="btn btn--danger" disabled={busy} onClick={() => save("rejected")}>{t("Reject problem")}</button>
        )}
        {problem.status !== "draft" && (
          <button type="button" className="btn" disabled={busy} onClick={() => save("draft")}>{t("Move back to draft")}</button>
        )}
      </div>
    </div>
  );
}

function GeneratePanel({ onOpen }) {
  const t = useT();
  const [topic, setTopic] = useState("");
  const [difficulty, setDifficulty] = useState("easy");
  const [count, setCount] = useState(1);
  const [jobs, setJobs] = useState([]);
  const [error, setError] = useState(null);
  const [sending, setSending] = useState(false);

  const load = useCallback(() => adminJobs().then((res) => setJobs(res.data)).catch(() => {}), []);
  useEffect(() => {
    load();
  }, [load]);
  const active = jobs.some((j) => j.status === "queued" || j.status === "running");
  useEffect(() => {
    if (!active) return undefined;
    const timer = setInterval(load, 4000);
    return () => clearInterval(timer);
  }, [active, load]);

  const submit = async (e) => {
    e.preventDefault();
    if (!topic.trim() || sending) return;
    setSending(true);
    setError(null);
    try {
      await adminGenerate(topic.trim(), difficulty, Number(count));
      await load();
    } catch (err) {
      setError(getErrorMessage(err, t("Couldn't create the job.")));
    } finally {
      setSending(false);
    }
  };

  return (
    <div>
      <div className="card card-pad">
        <p className="card-sub" style={{ marginBottom: 14 }}>
          {t("Pipeline: Author → Reference solution → Test design →")} <strong>{t("real sandbox run")}</strong> {t("→ Independent solver →")}
          <strong> {t("cross-check in the sandbox")}</strong> {t("(on a mismatch the Arbiter decides) → Reviewer. Generated problems are always in draft status. Each problem takes a few minutes with a local model.")}
        </p>
        <form className="form-grid admin-form" onSubmit={submit}>
          <label className="field field--wide"><span className="label">{t("Topic")}</span>
            <input className="input" placeholder={t("e.g. prefix sums, palindromic strings, BFS on a grid")} value={topic} onChange={(e) => setTopic(e.target.value)} maxLength={200} />
          </label>
          <label className="field"><span className="label">{t("Difficulty")}</span>
            <select className="input" value={difficulty} onChange={(e) => setDifficulty(e.target.value)}>
              <option value="easy">{t("Easy")}</option><option value="medium">{t("Medium")}</option><option value="hard">{t("Hard")}</option>
            </select>
          </label>
          <label className="field"><span className="label">{t("Number of problems")}</span>
            <input className="input" type="number" min="1" max="5" value={count} onChange={(e) => setCount(e.target.value)} />
          </label>
          <div className="actions field--wide">
            <button type="submit" className="btn btn--primary" disabled={sending || !topic.trim()}>
              <Icon name="sparkle" size={16} /> {t("Generate")}
            </button>
          </div>
        </form>
        {error && <div className="note note--err">{error}</div>}
      </div>

      <h2 className="section-title">{t("Recent jobs")}</h2>
      {jobs.length === 0 && <p className="page-sub">{t("No jobs yet.")}</p>}
      <ul className="job-list">
        {jobs.map((j) => (
          <li key={j.id} className="card card-pad job">
            <div className="job-head">
              <span className={`badge ${j.status === "succeeded" ? "badge--ok" : j.status === "failed" ? "badge--err" : "badge--warn"}`}>
                {(j.status === "queued" || j.status === "running") && <span className="spinner" />} {t(JOB_STATUS[j.status] || j.status)}
              </span>
              <span className="job-topic">{j.topic}</span>
              <DifficultyBadge value={j.difficulty} />
              {j.problem_id && (
                <button type="button" className="btn btn--sm" onClick={() => onOpen(j.problem_id)}>{t("View draft")}</button>
              )}
            </div>
            {j.error && <div className="field-hint job-error">{j.error}</div>}
            {j.log.length > 0 && (
              <details>
                <summary className="field-hint">{t("Log (")}{j.log.length} steps)</summary>
                <PipelineLog entries={j.log} />
              </details>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function ProblemAdminPage({ onTryProblem }) {
  const t = useT();
  const [tab, setTab] = useState("draft");
  const [problems, setProblems] = useState(null);
  const [selected, setSelected] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(() => {
    if (tab === "generate") return;
    adminListProblems(tab)
      .then((res) => setProblems(res.data))
      .catch((err) => setError(getErrorMessage(err, t("Couldn't load the problem list."))));
  }, [tab, t]);
  useEffect(() => {
    setProblems(null);
    setError(null);
    load();
  }, [load]);

  return (
    <div className="page page--wide">
      <header className="page-head">
        <h1 className="page-title">{t("Problem admin")}</h1>
        <p className="page-sub">{t("Review problems before members see them. AI-authored problems have been verified in the sandbox but still need a human read-through.")}</p>
      </header>
      <div className="segmented admin-tabs" role="tablist">
        {TABS.map((tp) => (
          <button key={tp.key} type="button" role="tab" aria-pressed={tab === tp.key} onClick={() => { setTab(tp.key); setSelected(null); }}>
            {t(tp.label)}
          </button>
        ))}
      </div>
      {error && <div className="note note--err">{error}</div>}

      {tab === "generate" ? (
        <GeneratePanel onOpen={(id) => { setTab("draft"); setSelected(id); }} />
      ) : (
        <div className="admin-grid">
          <ul className="admin-list">
            {!problems && !error && <li className="page-sub"><span className="spinner" /> {t("Loading…")}</li>}
            {problems?.length === 0 && <li className="page-sub">{t("No problems.")}</li>}
            {problems?.map((p) => (
              <li key={p.id}>
                <button type="button" className="admin-item" aria-pressed={selected === p.id} onClick={() => setSelected(p.id)}>
                  <span className="admin-item-title">{p.title}</span>
                  <span className="admin-item-meta">
                    <DifficultyBadge value={p.difficulty} />
                    {p.source === "ai" && <span className="tag">{t("AI")}</span>}
                    {p.review?.approve === false && <span className="tag tag--warn">{t("needs review")}</span>}
                    <span>{t("{tests} test · {solvers} solved", { tests: p.tests, solvers: p.solvers })}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <div className="admin-pane">
            {selected ? (
              <ProblemEditor key={selected} id={selected} onChanged={load} onTry={onTryProblem} />
            ) : (
              <div className="card card-pad page-sub">{t("Select a problem from the list on the left.")}</div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
