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
  { key: "draft", label: "Nháp chờ duyệt" },
  { key: "published", label: "Đã xuất bản" },
  { key: "rejected", label: "Đã loại" },
  { key: "generate", label: "Soạn đề bằng AI" },
];
const AGENT_LABEL = {
  author: "Tác giả", reference: "Lời giải mẫu", test_designer: "Thiết kế test", sandbox: "Sandbox",
  independent_solver: "Giải độc lập", cross_check: "Đối chứng", arbiter: "Trọng tài", reviewer: "Phản biện",
  validator: "Kiểm tra cuối",
};
const JOB_STATUS = { queued: "Đang chờ", running: "Đang chạy", succeeded: "Xong", failed: "Thất bại" };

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
      .catch((err) => !cancelled && setMessage({ tone: "err", text: getErrorMessage(err, "Không tải được đề.") }));
    return () => {
      cancelled = true;
    };
  }, [id]);

  if (!problem || !form) return message ? <div className={`note note--${message.tone}`}>{message.text}</div> : <p className="page-sub"><span className="spinner" /> Đang tải…</p>;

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
      setMessage({ tone: "ok", text: status === "published" ? "Đã xuất bản." : status === "rejected" ? "Đã loại đề." : "Đã lưu." });
      onChanged();
    } catch (err) {
      setMessage({ tone: "err", text: getErrorMessage(err, "Không lưu được.") });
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
          <div className="card-sub">{problem.slug} · {problem.source === "ai" ? "AI soạn" : "Viết tay"} · {problem.tests.length} test</div>
        </div>
        <button type="button" className="btn btn--sm" onClick={() => onTry(problem.slug)}><Icon name="play" size={14} /> Thử giải</button>
      </div>

      {problem.source === "ai" && (reviewer || review.agreement) && (
        <div className={`note ${reviewer?.approve ? "note--ok" : ""}`}>
          <strong>Phản biện AI:</strong> {reviewer?.approve ? "đề nghị duyệt" : "cần xem lại"} · rõ ràng {reviewer?.clarity}/5
          {reviewer && !reviewer.difficulty_ok && ` · độ khó nên là "${reviewer.suggested_difficulty}"`}
          {review.agreement && ` · lời giải độc lập khớp ${review.agreement.agree}/${review.agreement.total} test`}
          {review.agreement?.ambiguous && " · ⚠ đề có thể mơ hồ"}
          {reviewer?.issues?.length > 0 && (
            <ul className="issue-list">{reviewer.issues.map((it, i) => <li key={i}>{it}</li>)}</ul>
          )}
          {review.warnings?.length > 0 && <div className="field-hint">{review.warnings.join("; ")}</div>}
        </div>
      )}

      <div className="form-grid admin-form">
        <label className="field"><span className="label">Tiêu đề</span><input className="input" value={form.title} onChange={set("title")} /></label>
        <label className="field"><span className="label">Độ khó</span>
          <select className="input" value={form.difficulty} onChange={set("difficulty")}>
            <option value="easy">Dễ</option><option value="medium">Trung bình</option><option value="hard">Khó</option>
          </select>
        </label>
        <label className="field"><span className="label">Thời gian (ms)</span><input className="input" type="number" min="100" max="10000" value={form.time_limit_ms} onChange={set("time_limit_ms")} /></label>
        <label className="field"><span className="label">Bộ nhớ (MB)</span><input className="input" type="number" min="32" max="1024" value={form.memory_mb} onChange={set("memory_mb")} /></label>
        <label className="field field--wide"><span className="label">Chủ đề (phân cách bởi dấu phẩy)</span><input className="input" value={form.topics} onChange={set("topics")} /></label>
      </div>

      <div className="field">
        <span className="label">
          Đề bài <button type="button" className="sb-link" onClick={() => setPreview((v) => !v)}>{preview ? "Sửa" : "Xem trước"}</button>
        </span>
        {preview ? <div className="card card-pad"><Markdown text={form.statement_md} /></div>
          : <textarea className="input admin-textarea" rows={8} value={form.statement_md} onChange={set("statement_md")} />}
      </div>
      <div className="form-grid admin-form">
        <label className="field"><span className="label">Đầu vào</span><textarea className="input" rows={3} value={form.input_format} onChange={set("input_format")} /></label>
        <label className="field"><span className="label">Đầu ra</span><textarea className="input" rows={3} value={form.output_format} onChange={set("output_format")} /></label>
        <label className="field field--wide"><span className="label">Giới hạn</span><textarea className="input" rows={2} value={form.constraints_md} onChange={set("constraints_md")} /></label>
      </div>

      <details className="admin-block" open>
        <summary>Test ({problem.tests.length}) — đáp án được sinh bằng cách chạy lời giải mẫu trong sandbox</summary>
        <table className="coin-table test-table">
          <thead><tr><th>#</th><th>Loại</th><th>Đầu vào</th><th>Đáp án</th></tr></thead>
          <tbody>
            {problem.tests.map((t) => (
              <tr key={t.idx}>
                <td>{t.idx}</td>
                <td>{t.is_sample ? <span className="badge badge--ok">mẫu</span> : TAG_TEXT[t.tag] || t.tag}</td>
                <td><pre className="cell-pre">{t.input.length > 160 ? `${t.input.slice(0, 160)}… (${t.input_chars} ký tự)` : t.input}</pre></td>
                <td><pre className="cell-pre">{t.expected.length > 80 ? `${t.expected.slice(0, 80)}…` : t.expected}</pre></td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
      <details className="admin-block">
        <summary>Lời giải mẫu{review.approach ? ` — ${review.approach}` : ""}</summary>
        <pre className="md-pre">{problem.reference_solution}</pre>
      </details>
      {problem.generator_code && (
        <details className="admin-block">
          <summary>Generator (sinh test ngẫu nhiên, tìm phản ví dụ)</summary>
          <pre className="md-pre">{problem.generator_code}</pre>
        </details>
      )}
      {review.pipeline && (
        <details className="admin-block">
          <summary>Nhật ký pipeline multi-agent</summary>
          <PipelineLog entries={review.pipeline} />
        </details>
      )}

      {message && <div className={`note note--${message.tone}`}>{message.text}</div>}
      <div className="actions">
        <button type="button" className="btn" disabled={busy} onClick={() => save()}>Lưu thay đổi</button>
        {problem.status !== "published" && (
          <button type="button" className="btn btn--primary" disabled={busy} onClick={() => save("published")}>
            <Icon name="check" size={16} /> Xuất bản
          </button>
        )}
        {problem.status !== "rejected" && (
          <button type="button" className="btn btn--danger" disabled={busy} onClick={() => save("rejected")}>Loại đề</button>
        )}
        {problem.status !== "draft" && (
          <button type="button" className="btn" disabled={busy} onClick={() => save("draft")}>Chuyển về nháp</button>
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
      setError(getErrorMessage(err, "Không tạo được job."));
    } finally {
      setSending(false);
    }
  };

  return (
    <div>
      <div className="card card-pad">
        <p className="card-sub" style={{ marginBottom: 14 }}>
          Pipeline: Tác giả → Lời giải mẫu → Thiết kế test → <strong>sandbox chạy thật</strong> → Giải độc lập →
          <strong> đối chứng trong sandbox</strong> (lệch thì Trọng tài phân xử) → Phản biện. Đề sinh ra luôn ở trạng thái
          nháp. Mỗi đề mất vài phút với model cục bộ.
        </p>
        <form className="form-grid admin-form" onSubmit={submit}>
          <label className="field field--wide"><span className="label">Chủ đề</span>
            <input className="input" placeholder="ví dụ: mảng cộng dồn, xâu đối xứng, BFS trên lưới" value={topic} onChange={(e) => setTopic(e.target.value)} maxLength={200} />
          </label>
          <label className="field"><span className="label">Độ khó</span>
            <select className="input" value={difficulty} onChange={(e) => setDifficulty(e.target.value)}>
              <option value="easy">Dễ</option><option value="medium">Trung bình</option><option value="hard">Khó</option>
            </select>
          </label>
          <label className="field"><span className="label">Số đề</span>
            <input className="input" type="number" min="1" max="5" value={count} onChange={(e) => setCount(e.target.value)} />
          </label>
          <div className="actions field--wide">
            <button type="submit" className="btn btn--primary" disabled={sending || !topic.trim()}>
              <Icon name="sparkle" size={16} /> Soạn đề
            </button>
          </div>
        </form>
        {error && <div className="note note--err">{error}</div>}
      </div>

      <h2 className="section-title">Các job gần đây</h2>
      {jobs.length === 0 && <p className="page-sub">Chưa có job nào.</p>}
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
                <button type="button" className="btn btn--sm" onClick={() => onOpen(j.problem_id)}>Xem nháp</button>
              )}
            </div>
            {j.error && <div className="field-hint job-error">{j.error}</div>}
            {j.log.length > 0 && (
              <details>
                <summary className="field-hint">Nhật ký ({j.log.length} bước)</summary>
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
      .catch((err) => setError(getErrorMessage(err, "Không tải được danh sách đề.")));
  }, [tab]);
  useEffect(() => {
    setProblems(null);
    setError(null);
    load();
  }, [load]);

  return (
    <div className="page page--wide">
      <header className="page-head">
        <h1 className="page-title">Quản trị đề</h1>
        <p className="page-sub">Duyệt đề trước khi thành viên thấy. Đề do AI soạn đã được kiểm chứng bằng sandbox nhưng vẫn cần người đọc lại.</p>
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
            {!problems && !error && <li className="page-sub"><span className="spinner" /> Đang tải…</li>}
            {problems?.length === 0 && <li className="page-sub">Không có đề nào.</li>}
            {problems?.map((p) => (
              <li key={p.id}>
                <button type="button" className="admin-item" aria-pressed={selected === p.id} onClick={() => setSelected(p.id)}>
                  <span className="admin-item-title">{p.title}</span>
                  <span className="admin-item-meta">
                    <DifficultyBadge value={p.difficulty} />
                    {p.source === "ai" && <span className="tag">AI</span>}
                    {p.review?.approve === false && <span className="tag tag--warn">cần xem</span>}
                    <span>{p.tests} test · {p.solvers} giải</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <div className="admin-pane">
            {selected ? (
              <ProblemEditor key={selected} id={selected} onChanged={load} onTry={onTryProblem} />
            ) : (
              <div className="card card-pad page-sub">Chọn một đề ở danh sách bên trái.</div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
