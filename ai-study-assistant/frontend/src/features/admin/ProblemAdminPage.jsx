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

const TABS = [
  { key: "draft", label: "Drafts pending review" },
  { key: "published", label: "Published" },
  { key: "rejected", label: "Rejected" },
  { key: "generate", label: "Generate with AI" },
];
const AGENT_LABEL = {
  author: "Author", reference: "Reference solution", test_designer: "Test design", sandbox: "Sandbox",
  independent_solver: "Independent solver", cross_check: "Cross-check", arbiter: "Arbiter", reviewer: "Reviewer",
  validator: "Final validation",
};
const JOB_STATUS = { queued: "Queued", running: "Running", succeeded: "Done", failed: "Failed" };

function PipelineLog({ entries }) {
  if (!entries?.length) return null;
  return (
    <ol className="agent-log">
      {entries.map((e, i) => (
        <li key={i} className={`agent-log-item is-${e.status}`}>
          <span className="agent-name">{AGENT_LABEL[e.agent] || e.agent}</span>
          <span className="agent-status">{e.status}{e.decision ? ` · ${e.decision}` : ""}{e.ms != null ? ` · ${(e.ms / 1000).toFixed(1)}s` : ""}</span>
          {e.note && <span className="agent-note">{e.note}</span>}
        </li>
      ))}
    </ol>
  );
}

function ProblemEditor({ id, onChanged, onTry }) {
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
      .catch((err) => !cancelled && setMessage({ tone: "err", text: getErrorMessage(err, "Couldn't load the problem.") }));
    return () => {
      cancelled = true;
    };
  }, [id]);

  if (!problem || !form) return message ? <div className={`note note--${message.tone}`}>{message.text}</div> : <p className="page-sub"><span className="spinner" /> Loading…</p>;

  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));
  const save = async (status) => {
    setBusy(true);
    setMessage(null);
    try {
      await adminUpdateProblem(id, {
        ...form,
        time_limit_ms: Number(form.time_limit_ms),
        memory_mb: Number(form.memory_mb),
        topics: form.topics.split(",").map((t) => t.trim()).filter(Boolean),
        ...(status ? { status } : {}),
      });
      setProblem((p) => ({ ...p, ...(status ? { status } : {}) }));
      setMessage({ tone: "ok", text: status === "published" ? "Published." : status === "rejected" ? "Problem rejected." : "Saved." });
      onChanged();
    } catch (err) {
      setMessage({ tone: "err", text: getErrorMessage(err, "Couldn't save.") });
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
          <div className="card-sub">{problem.slug} · {problem.source === "ai" ? "AI-authored" : "Handwritten"} · {problem.tests.length} test</div>
        </div>
        <button type="button" className="btn btn--sm" onClick={() => onTry(problem.slug)}><Icon name="play" size={14} /> Try it</button>
      </div>

      {problem.source === "ai" && (reviewer || review.agreement) && (
        <div className={`note ${reviewer?.approve ? "note--ok" : ""}`}>
          <strong>AI review:</strong> {reviewer?.approve ? "recommend approval" : "needs another look"} · clarity {reviewer?.clarity}/5
          {reviewer && !reviewer.difficulty_ok && ` · difficulty should be "${reviewer.suggested_difficulty}"`}
          {review.agreement && ` · independent solution matches ${review.agreement.agree}/${review.agreement.total} test`}
          {review.agreement?.ambiguous && " · ⚠ problem may be ambiguous"}
          {reviewer?.issues?.length > 0 && (
            <ul className="issue-list">{reviewer.issues.map((it, i) => <li key={i}>{it}</li>)}</ul>
          )}
          {review.warnings?.length > 0 && <div className="field-hint">{review.warnings.join("; ")}</div>}
        </div>
      )}

      <div className="form-grid admin-form">
        <label className="field"><span className="label">Title</span><input className="input" value={form.title} onChange={set("title")} /></label>
        <label className="field"><span className="label">Difficulty</span>
          <select className="input" value={form.difficulty} onChange={set("difficulty")}>
            <option value="easy">Easy</option><option value="medium">Medium</option><option value="hard">Hard</option>
          </select>
        </label>
        <label className="field"><span className="label">Time limit (ms)</span><input className="input" type="number" min="100" max="10000" value={form.time_limit_ms} onChange={set("time_limit_ms")} /></label>
        <label className="field"><span className="label">Memory (MB)</span><input className="input" type="number" min="32" max="1024" value={form.memory_mb} onChange={set("memory_mb")} /></label>
        <label className="field field--wide"><span className="label">Topics (comma-separated)</span><input className="input" value={form.topics} onChange={set("topics")} /></label>
      </div>

      <div className="field">
        <span className="label">
          Problem statement <button type="button" className="sb-link" onClick={() => setPreview((v) => !v)}>{preview ? "Edit" : "Preview"}</button>
        </span>
        {preview ? <div className="card card-pad"><Markdown text={form.statement_md} /></div>
          : <textarea className="input admin-textarea" rows={8} value={form.statement_md} onChange={set("statement_md")} />}
      </div>
      <div className="form-grid admin-form">
        <label className="field"><span className="label">Input</span><textarea className="input" rows={3} value={form.input_format} onChange={set("input_format")} /></label>
        <label className="field"><span className="label">Output</span><textarea className="input" rows={3} value={form.output_format} onChange={set("output_format")} /></label>
        <label className="field field--wide"><span className="label">Constraints</span><textarea className="input" rows={2} value={form.constraints_md} onChange={set("constraints_md")} /></label>
      </div>

      <details className="admin-block" open>
        <summary>Test ({problem.tests.length}) — answers are generated by running the reference solution in the sandbox</summary>
        <table className="coin-table test-table">
          <thead><tr><th>#</th><th>Type</th><th>Input</th><th>Answer</th></tr></thead>
          <tbody>
            {problem.tests.map((t) => (
              <tr key={t.idx}>
                <td>{t.idx}</td>
                <td>{t.is_sample ? <span className="badge badge--ok">sample</span> : TAG_TEXT[t.tag] || t.tag}</td>
                <td><pre className="cell-pre">{t.input.length > 160 ? `${t.input.slice(0, 160)}… (${t.input_chars} chars)` : t.input}</pre></td>
                <td><pre className="cell-pre">{t.expected.length > 80 ? `${t.expected.slice(0, 80)}…` : t.expected}</pre></td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
      <details className="admin-block">
        <summary>Reference solution{review.approach ? ` — ${review.approach}` : ""}</summary>
        <pre className="md-pre">{problem.reference_solution}</pre>
      </details>
      {problem.generator_code && (
        <details className="admin-block">
          <summary>Generator (random test generation, counterexample search)</summary>
          <pre className="md-pre">{problem.generator_code}</pre>
        </details>
      )}
      {review.pipeline && (
        <details className="admin-block">
          <summary>Multi-agent pipeline log</summary>
          <PipelineLog entries={review.pipeline} />
        </details>
      )}

      {message && <div className={`note note--${message.tone}`}>{message.text}</div>}
      <div className="actions">
        <button type="button" className="btn" disabled={busy} onClick={() => save()}>Save changes</button>
        {problem.status !== "published" && (
          <button type="button" className="btn btn--primary" disabled={busy} onClick={() => save("published")}>
            <Icon name="check" size={16} /> Publish
          </button>
        )}
        {problem.status !== "rejected" && (
          <button type="button" className="btn btn--danger" disabled={busy} onClick={() => save("rejected")}>Reject problem</button>
        )}
        {problem.status !== "draft" && (
          <button type="button" className="btn" disabled={busy} onClick={() => save("draft")}>Move back to draft</button>
        )}
      </div>
    </div>
  );
}

function GeneratePanel({ onOpen }) {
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
      setError(getErrorMessage(err, "Couldn't create the job."));
    } finally {
      setSending(false);
    }
  };

  return (
    <div>
      <div className="card card-pad">
        <p className="card-sub" style={{ marginBottom: 14 }}>
          Pipeline: Author → Reference solution → Test design → <strong>real sandbox run</strong> → Independent solver →
          <strong> cross-check in the sandbox</strong> (on a mismatch the Arbiter decides) → Reviewer. Generated problems are always in
          draft status. Each problem takes a few minutes with a local model.
        </p>
        <form className="form-grid admin-form" onSubmit={submit}>
          <label className="field field--wide"><span className="label">Topic</span>
            <input className="input" placeholder="e.g. prefix sums, palindromic strings, BFS on a grid" value={topic} onChange={(e) => setTopic(e.target.value)} maxLength={200} />
          </label>
          <label className="field"><span className="label">Difficulty</span>
            <select className="input" value={difficulty} onChange={(e) => setDifficulty(e.target.value)}>
              <option value="easy">Easy</option><option value="medium">Medium</option><option value="hard">Hard</option>
            </select>
          </label>
          <label className="field"><span className="label">Number of problems</span>
            <input className="input" type="number" min="1" max="5" value={count} onChange={(e) => setCount(e.target.value)} />
          </label>
          <div className="actions field--wide">
            <button type="submit" className="btn btn--primary" disabled={sending || !topic.trim()}>
              <Icon name="sparkle" size={16} /> Generate
            </button>
          </div>
        </form>
        {error && <div className="note note--err">{error}</div>}
      </div>

      <h2 className="section-title">Recent jobs</h2>
      {jobs.length === 0 && <p className="page-sub">No jobs yet.</p>}
      <ul className="job-list">
        {jobs.map((j) => (
          <li key={j.id} className="card card-pad job">
            <div className="job-head">
              <span className={`badge ${j.status === "succeeded" ? "badge--ok" : j.status === "failed" ? "badge--err" : "badge--warn"}`}>
                {(j.status === "queued" || j.status === "running") && <span className="spinner" />} {JOB_STATUS[j.status] || j.status}
              </span>
              <span className="job-topic">{j.topic}</span>
              <DifficultyBadge value={j.difficulty} />
              {j.problem_id && (
                <button type="button" className="btn btn--sm" onClick={() => onOpen(j.problem_id)}>View draft</button>
              )}
            </div>
            {j.error && <div className="field-hint job-error">{j.error}</div>}
            {j.log.length > 0 && (
              <details>
                <summary className="field-hint">Log ({j.log.length} steps)</summary>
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
  const [tab, setTab] = useState("draft");
  const [problems, setProblems] = useState(null);
  const [selected, setSelected] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(() => {
    if (tab === "generate") return;
    adminListProblems(tab)
      .then((res) => setProblems(res.data))
      .catch((err) => setError(getErrorMessage(err, "Couldn't load the problem list.")));
  }, [tab]);
  useEffect(() => {
    setProblems(null);
    setError(null);
    load();
  }, [load]);

  return (
    <div className="page page--wide">
      <header className="page-head">
        <h1 className="page-title">Problem admin</h1>
        <p className="page-sub">Review problems before members see them. AI-authored problems have been verified in the sandbox but still need a human read-through.</p>
      </header>
      <div className="segmented admin-tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t.key} type="button" role="tab" aria-pressed={tab === t.key} onClick={() => { setTab(t.key); setSelected(null); }}>
            {t.label}
          </button>
        ))}
      </div>
      {error && <div className="note note--err">{error}</div>}

      {tab === "generate" ? (
        <GeneratePanel onOpen={(id) => { setTab("draft"); setSelected(id); }} />
      ) : (
        <div className="admin-grid">
          <ul className="admin-list">
            {!problems && !error && <li className="page-sub"><span className="spinner" /> Loading…</li>}
            {problems?.length === 0 && <li className="page-sub">No problems.</li>}
            {problems?.map((p) => (
              <li key={p.id}>
                <button type="button" className="admin-item" aria-pressed={selected === p.id} onClick={() => setSelected(p.id)}>
                  <span className="admin-item-title">{p.title}</span>
                  <span className="admin-item-meta">
                    <DifficultyBadge value={p.difficulty} />
                    {p.source === "ai" && <span className="tag">AI</span>}
                    {p.review?.approve === false && <span className="tag tag--warn">needs review</span>}
                    <span>{p.tests} test · {p.solvers} solved</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <div className="admin-pane">
            {selected ? (
              <ProblemEditor key={selected} id={selected} onChanged={load} onTry={onTryProblem} />
            ) : (
              <div className="card card-pad page-sub">Select a problem from the list on the left.</div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
