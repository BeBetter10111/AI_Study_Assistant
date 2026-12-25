import { useCallback, useEffect, useState } from "react";
import { getErrorMessage, teacherApi } from "../../services/api";
import BlueprintEditor from "./BlueprintEditor";
import BlueprintView from "./BlueprintView";
import { ClassMastery, ClassStats, ExamStats } from "./ExamStats";
import { SUBJECT_NAMES, TERM_NAMES, fmt } from "./labels";
import PaperEditor from "./PaperEditor";
import PhotoReview from "./PhotoReview";
import PrintSheet from "./PrintSheet";
import "./teacher.css";

import { msg } from "../../i18n/language";
import { useT } from "../../i18n/useT";
const STATUS = {
  draft: [msg("Nháp"), ""],
  blueprint_pending: [msg("AI đang lập ma trận…"), "warn"],
  blueprint_ready: [msg("Chờ duyệt ma trận"), "warn"],
  blueprint_approved: [msg("Đã duyệt ma trận"), ""],
  generating: [msg("AI đang sinh đề…"), "warn"],
  paper_ready: [msg("Chờ giao đề"), "warn"],
  published: [msg("Đang giao cho lớp"), "ok"],
  closed: [msg("Đã đóng"), ""],
};
const BUSY = ["blueprint_pending", "generating"];

function StatusBadge({ status }) {
  const t = useT();
  const [label, tone] = STATUS[status] || [status, ""];
  return <span className={`badge${tone ? ` badge--${tone}` : ""}`}>{t(label)}</span>;
}

// Teacher home: the class, the practice tests (AI: matrix + specification → approve → paper → check → publish)
// and the class statistics.
export default function TeacherPage() {
  const t = useT();
  const [tab, setTab] = useState("exams");
  const [cls, setCls] = useState(null);
  const [error, setError] = useState(null);
  const [openId, setOpenId] = useState(null);

  useEffect(() => {
    teacherApi
      .myClass()
      .then((r) => setCls(r.data))
      .catch((err) => setError(getErrorMessage(err, t("Không tải được lớp của thầy/cô."))));
  }, [t]);

  return (
    <div className="page page--wide">
      <div className="page-head">
        <h1 className="page-title">👩‍🏫 {cls ? t("Lớp {name}", { name: cls.name }) : t("Lớp của tôi")}</h1>
        {cls && (
          <p className="page-sub">
            {t("Khối {grade}", { grade: cls.grade })}
            {cls.school_year ? t(" · Năm học {year}", { year: cls.school_year }) : ""} ·{" "}
            {t("{n} học sinh · Mã lớp", { n: cls.student_count })}{" "}
            <b className="tc-code">{cls.join_code}</b>
          </p>
        )}
      </div>
      {error && <p className="note note--err">{error}</p>}
      {cls && (
        <>
          <div className="segmented" style={{ marginBottom: 16 }}>
            {[
              ["exams", t("Đề ôn luyện")],
              ["stats", t("Bảng điểm")],
              ["class", t("Học sinh")],
            ].map(([key, label]) => (
              <button
                key={key}
                type="button"
                aria-pressed={tab === key}
                onClick={() => {
                  setTab(key);
                  setOpenId(null);
                }}
              >
                {label}
              </button>
            ))}
          </div>
          {tab === "class" && <Roster cls={cls} />}
          {tab === "stats" && (
            <div className="tc-stats">
              <ClassStats />
              <ClassMastery />
            </div>
          )}
          {tab === "exams" &&
            (openId ? (
              <ExamWorkspace examId={openId} students={cls.students} onBack={() => setOpenId(null)} />
            ) : (
              <ExamList cls={cls} onOpen={setOpenId} />
            ))}
        </>
      )}
    </div>
  );
}

function Roster({ cls }) {
  const t = useT();
  return (
    <div className="card card-pad">
      <p className="tc-muted">
        {t("Học sinh đăng nhập bằng mã lớp")} <b className="tc-code">{cls.join_code}</b>{t(", chọn tên rồi nhập mã PIN. Quản trị viên thêm, xóa học sinh và cấp lại mã PIN.")}
      </p>
      <div className="tc-roster">
        {cls.students.map((s) => (
          <div key={s.id} className="tc-roster-item">
            <span className="tc-login-avatar">{s.avatar}</span> {s.name}
            {s.locked && <span className="badge badge--warn">{t("Tạm khóa")}</span>}
          </div>
        ))}
      </div>
    </div>
  );
}

function ExamList({ cls, onOpen }) {
  const t = useT();
  const [exams, setExams] = useState(null);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState(null);

  const load = useCallback(() => {
    teacherApi
      .listExams()
      .then((r) => setExams(r.data))
      .catch((err) => setError(getErrorMessage(err, t("Không tải được danh sách đề."))));
  }, [t]);
  useEffect(() => {
    load();
  }, [load]);

  return (
    <>
      {error && <p className="note note--err">{error}</p>}
      {creating ? (
        <NewExam cls={cls} onCancel={() => setCreating(false)} onCreated={(e) => onOpen(e.id)} />
      ) : (
        <div className="actions tc-actions-left">
          <button type="button" className="btn btn--primary" onClick={() => setCreating(true)} disabled={!cls.ai_subjects.length}>
            {t("+ Tạo đề ôn luyện")}
          </button>
          {!cls.ai_subjects.length && (
            <span className="tc-muted">{t("Chưa có dữ liệu chương trình cho khối {grade}: hiện chỉ hỗ trợ lớp 1.", { grade: cls.grade })}</span>
          )}
        </div>
      )}
      <div className="card card-pad">
        <table className="coin-table tc-table">
          <thead>
            <tr>
              <th>{t("Đề")}</th>
              <th>{t("Môn")}</th>
              <th>{t("Thời điểm")}</th>
              <th>{t("Trạng thái")}</th>
              <th>{t("Đã làm")}</th>
            </tr>
          </thead>
          <tbody>
            {(exams || []).map((e) => (
              <tr key={e.id} className="tc-click" onClick={() => onOpen(e.id)}>
                <td>
                  <b>{e.title}</b>
                  <div className="tc-muted">{e.origin === "ai" ? t("AI hỗ trợ") : t("Tự soạn")}</div>
                </td>
                <td>{e.subject_title}</td>
                <td>{e.term_name}</td>
                <td>
                  <StatusBadge status={e.status} />
                </td>
                <td>
                  {e.done}/{cls.student_count}
                  {e.advice_new > 0 && (
                    <div>
                      <span className="badge badge--ok">{t("{n} gợi ý mới", { n: e.advice_new })}</span>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {exams && !exams.length && <p className="tc-muted">{t("Chưa có đề nào.")}</p>}
      </div>
    </>
  );
}

function NewExam({ cls, onCancel, onCreated }) {
  const t = useT();
  const [form, setForm] = useState({
    title: "",
    subject: cls.ai_subjects[0] || "toan",
    term: "cuoi_hk1",
    mode: "ai",
    n_questions: 10,
    duration_min: 35,
    M1: 50,
    M2: 30,
    M3: 20,
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const mixTotal = Number(form.M1) + Number(form.M2) + Number(form.M3);

  const create = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await teacherApi.createExam({
        title: form.title,
        subject: form.subject,
        term: form.term,
        mode: form.mode,
        n_questions: Number(form.n_questions),
        duration_min: Number(form.duration_min),
        mix: { M1: Number(form.M1), M2: Number(form.M2), M3: Number(form.M3) },
      });
      onCreated(res.data);
    } catch (err) {
      setError(getErrorMessage(err, t("Không tạo được đề.")));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="card card-pad" onSubmit={create}>
      <h2 className="card-title">{t("Tạo đề ôn luyện")}</h2>
      <div className="form-grid">
        <label className="field">
          <span className="label">{t("Tên đề")}</span>
          <input className="input" value={form.title} onChange={set("title")} required maxLength={200} placeholder={t("Ôn tập cuối học kì I – Đề 1")} />
        </label>
        <label className="field">
          <span className="label">{t("Môn")}</span>
          <select className="input" value={form.subject} onChange={set("subject")}>
            {cls.ai_subjects.map((s) => (
              <option key={s} value={s}>
                {t(SUBJECT_NAMES[s])}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="label">{t("Thời điểm kiểm tra")}</span>
          <select className="input" value={form.term} onChange={set("term")}>
            {Object.entries(TERM_NAMES).map(([k, v]) => (
              <option key={k} value={k}>
                {t(v)}
              </option>
            ))}
          </select>
          <span className="field-hint">{t("Chỉ gồm nội dung đã học đến thời điểm này.")}</span>
        </label>
        <label className="field">
          <span className="label">{t("Cách tạo")}</span>
          <select className="input" value={form.mode} onChange={set("mode")}>
            <option value="ai">{t("AI lập ma trận và đặc tả, thầy/cô duyệt")}</option>
            <option value="manual">{t("Tự lập ma trận và tự soạn")}</option>
          </select>
        </label>
        <label className="field">
          <span className="label">{t("Số câu")}</span>
          <input className="input input--num" type="number" min={4} max={30} value={form.n_questions} onChange={set("n_questions")} />
        </label>
        <label className="field">
          <span className="label">{t("Thời gian (phút)")}</span>
          <input className="input input--num" type="number" min={5} max={120} value={form.duration_min} onChange={set("duration_min")} />
        </label>
        <div className="field">
          <span className="label">{t("Tỷ lệ số câu theo mức (%)")}</span>
          <div className="tc-mix">
            {["M1", "M2", "M3"].map((lv) => (
              <label key={lv}>
                {lv}{" "}
                <input className="input input--num" type="number" min={0} max={100} value={form[lv]} onChange={set(lv)} />
              </label>
            ))}
          </div>
          <span className={`field-hint${mixTotal !== 100 ? " tc-bad" : ""}`}>{t("Tổng")} {mixTotal}% (phải bằng 100%)</span>
        </div>
      </div>
      {form.subject === "tieng_viet" && (
        <p className="note">
          {t("Đề Tiếng Việt trên app gồm đọc hiểu và kiến thức tiếng Việt (chấm tự động). Đọc thành tiếng và viết, thầy/cô kiểm tra riêng.")}
        </p>
      )}
      {error && <p className="note note--err">{error}</p>}
      <div className="actions">
        <button type="button" className="btn" onClick={onCancel}>
          {t("Hủy")}
        </button>
        <button type="submit" className="btn btn--primary" disabled={busy || mixTotal !== 100}>
          {busy ? t("Đang tạo…") : form.mode === "ai" ? t("Tạo và nhờ AI lập ma trận") : t("Tạo đề")}
        </button>
      </div>
    </form>
  );
}

function ExamWorkspace({ examId, students, onBack }) {
  const t = useT();
  const [exam, setExam] = useState(null);
  const [version, setVersion] = useState(0); // remounts the editors after each save / AI step
  const [error, setError] = useState(null);
  const [editing, setEditing] = useState(false);
  const [rejecting, setRejecting] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [view, setView] = useState("paper"); // paper | stats | photos (the last two once the test is published)
  const [printing, setPrinting] = useState(false);
  const donePrinting = useCallback(() => setPrinting(false), []);

  const apply = (data) => {
    setExam(data);
    setVersion((v) => v + 1);
  };

  const load = useCallback(() => {
    teacherApi
      .getExam(examId)
      .then((r) => apply(r.data))
      .catch((err) => setError(getErrorMessage(err, t("Không tải được đề."))));
  }, [examId, t]);
  useEffect(() => {
    load();
  }, [load]);

  // While the AI works, poll the exam until its status moves on.
  const busyStatus = exam && BUSY.includes(exam.status);
  useEffect(() => {
    if (!busyStatus) return undefined;
    const timer = setInterval(load, 3000);
    return () => clearInterval(timer);
  }, [busyStatus, load]);

  const act = async (fn) => {
    setBusy(true);
    setError(null);
    try {
      const res = await fn();
      if (res?.data) apply(res.data);
      return true;
    } catch (err) {
      setError(getErrorMessage(err, t("Không thực hiện được.")));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const download = async (answers) => {
    try {
      const res = await teacherApi.exportDocx(exam.id, answers);
      const url = URL.createObjectURL(res.data);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${exam.title}${answers ? t(" (kèm đáp án)") : ""}.docx`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(getErrorMessage(err, t("Không xuất được file Word.")));
    }
  };

  if (!exam) return error ? <p className="note note--err">{error}</p> : <p className="tc-muted">{t("Đang tải…")}</p>;
  const s = exam.status;
  const hasPaper = ["paper_ready", "published", "closed"].includes(s);

  return (
    <div className="tc-workspace">
      <div className="tc-ws-head">
        <button type="button" className="btn" onClick={onBack}>
          {t("⬅ Danh sách đề")}
        </button>
        <div>
          <h2 className="card-title">{exam.title}</h2>
          <p className="tc-muted">
            {exam.subject_title} · {exam.term_name} · {t("{n} phút", { n: exam.duration_min })} · <StatusBadge status={s} />
            {exam.origin === "ai" &&
              t(" · AI đã lập ma trận {used}/{max} lần", { used: exam.ai_tries_used, max: exam.ai_tries_max })}
          </p>
        </div>
        <div className="tc-ws-actions">
          {hasPaper && (
            <>
              <button type="button" className="btn" onClick={() => setPrinting(true)}>
                {t("🖨 In đề (có hình)")}
              </button>
              <button type="button" className="btn" onClick={() => download(false)}>
                {t("⬇ Word (đề)")}
              </button>
              <button type="button" className="btn" onClick={() => download(true)}>
                {t("⬇ Word (ma trận, đặc tả, đáp án)")}
              </button>
            </>
          )}
          {!BUSY.includes(s) && (
            <button
              type="button"
              className="btn btn--danger"
              onClick={async () => window.confirm(t("Xóa đề này và mọi kết quả làm bài?")) && (await act(() => teacherApi.deleteExam(exam.id))) && onBack()}
            >
              {t("Xóa đề")}
            </button>
          )}
        </div>
      </div>
      {exam.job_error && <p className="note note--err">{exam.job_error}</p>}
      {error && <p className="note note--err">{error}</p>}

      {BUSY.includes(s) && (
        <div className="card card-pad tc-wait">
          <span className="spinner" aria-hidden="true" />
          {s === "blueprint_pending"
            ? t("AI đang lập ma trận và bản đặc tả (lần {n}/{max})…", { n: exam.ai_tries_used + 1, max: exam.ai_tries_max })
            : exam.progress
              ? t(
                    "Đang soạn đề: đã có {done}/{total} câu. Câu theo mẫu có ngay, câu cần AI viết (đo độ dài, khối hình, đọc hiểu, từ ngữ…) mất thêm chút thời gian…",
                    exam.progress,
                  )
              : t("Đang soạn từng câu theo ma trận và đối chiếu lại…")}
        </div>
      )}

      {s === "draft" && !editing && (
        <div className="card card-pad">
          {exam.ai_tries_left > 0 && !exam.blueprint && exam.origin === "ai" ? (
            <div className="actions tc-actions-left">
              <button type="button" className="btn btn--primary" disabled={busy} onClick={() => act(() => teacherApi.generateBlueprint(exam.id))}>
                {t("Nhờ AI lập lại ma trận")}
              </button>
            </div>
          ) : (
            <>
              {exam.ai_tries_left === 0 && exam.reject_notes.length > 0 && (
                <p className="note">
                  {t("Đã dùng hết")} {exam.ai_tries_max} lần AI lập ma trận. Thầy/cô tự lập ma trận (bắt đầu từ đề xuất cuối của AI).
                </p>
              )}
              <BlueprintEditor key={version} exam={exam} onSaved={apply} />
            </>
          )}
        </div>
      )}

      {editing && (
        <div className="card card-pad">
          <BlueprintEditor
            key={version}
            exam={exam}
            onSaved={(d) => {
              apply(d);
              setEditing(false);
            }}
            onCancel={() => setEditing(false)}
          />
        </div>
      )}

      {!editing && exam.blueprint && s !== "draft" && (
        <details className="card card-pad" open={["blueprint_ready", "blueprint_approved"].includes(s)}>
          <summary className="card-title">{t("Ma trận và bản đặc tả")}</summary>
          <BlueprintView blueprint={exam.blueprint} />
          {s === "blueprint_ready" && (
            <div className="tc-decide">
              {rejecting ? (
                <div className="field">
                  <span className="label">{t("Thầy/cô muốn AI thay đổi gì? (không bắt buộc)")}</span>
                  <textarea className="input" rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
                  <div className="actions">
                    <button type="button" className="btn" onClick={() => setRejecting(false)}>
                      {t("Thôi")}
                    </button>
                    <button
                      type="button"
                      className="btn btn--primary"
                      disabled={busy}
                      onClick={async () => {
                        if (await act(() => teacherApi.rejectBlueprint(exam.id, note))) {
                          setRejecting(false);
                          setNote("");
                        }
                      }}
                    >
                      {exam.ai_tries_left > 0
                ? t("Yêu cầu AI lập lại (còn {n} lần)", { n: exam.ai_tries_left })
                : t("Chuyển sang tự lập ma trận")}
                    </button>
                  </div>
                </div>
              ) : (
                <div className="actions">
                  <button type="button" className="btn" onClick={() => setEditing(true)}>
                    {t("Tự chỉnh ma trận")}
                  </button>
                  {exam.can_reject && (
                    <button type="button" className="btn" onClick={() => setRejecting(true)}>
                      {t("Không chấp nhận")}{exam.ai_tries_left > 0 ? t(" (AI còn {n} lần)", { n: exam.ai_tries_left }) : ""}
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn--primary"
                    disabled={busy || exam.blueprint.errors.length > 0}
                    onClick={() => act(() => teacherApi.approveBlueprint(exam.id))}
                  >
                    {t("✓ Chấp nhận ma trận")}
                  </button>
                </div>
              )}
            </div>
          )}
          {["blueprint_approved", "paper_ready"].includes(s) && (
            <div className="actions">
              <button type="button" className="btn" onClick={() => setEditing(true)}>
                {t("Sửa ma trận")}{s === "paper_ready" ? t(" (đề sẽ phải soạn lại)") : ""}
              </button>
            </div>
          )}
        </details>
      )}

      {s === "blueprint_approved" && !editing && (
        <div className="card card-pad">
          <h3 className="tc-h3">{t("Sinh đề theo ma trận")}</h3>
          <p className="tc-muted">
            AI viết từng câu đúng yêu cầu cần đạt và mức độ của ô ma trận, kèm đáp án, điểm, hướng dẫn chấm và giải thích
            câu khó; sau đó đối chiếu từng câu với ma trận và bản đặc tả. Thầy/cô cũng có thể tự soạn.
          </p>
          <div className="actions tc-actions-left">
            <button type="button" className="btn btn--primary" disabled={busy} onClick={() => act(() => teacherApi.generatePaper(exam.id))}>
              {t("✨ AI sinh đề")}
            </button>
          </div>
          <PaperEditor key={version} exam={exam} onSaved={apply} />
        </div>
      )}

      {hasPaper && !editing && (
        <>
          {s === "paper_ready" && (
            <div className="actions tc-actions-left">
              <button
                type="button"
                className="btn btn--primary"
                disabled={busy || !exam.check?.ok}
                onClick={() => act(() => teacherApi.publish(exam.id))}
              >
                {t("📤 Giao đề cho lớp")}
              </button>
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => window.confirm(t("AI sinh lại toàn bộ đề? Các chỉnh sửa hiện tại sẽ mất.")) && act(() => teacherApi.generatePaper(exam.id))}
              >
                {t("AI sinh lại toàn bộ")}
              </button>
            </div>
          )}
          {(s === "published" || s === "closed") && (
            <div className="actions tc-actions-left">
              <button type="button" className="btn btn--primary" onClick={() => setView(view === "stats" ? "paper" : "stats")}>
                📊 {view === "stats" ? t("Xem đề") : t("Thống kê điểm")}
              </button>
              <button type="button" className="btn" onClick={() => setView(view === "photos" ? "paper" : "photos")}>
                📷 {view === "photos" ? t("Xem đề") : t("Bài làm trên giấy")}
              </button>
              {s === "published" ? (
                <button type="button" className="btn" disabled={busy} onClick={() => act(() => teacherApi.close(exam.id))}>
                  {t("Đóng đề")}
                </button>
              ) : (
                <button type="button" className="btn" disabled={busy} onClick={() => act(() => teacherApi.reopen(exam.id))}>
                  {t("Mở lại")}
                </button>
              )}
            </div>
          )}
          {view === "stats" && (s === "published" || s === "closed") ? (
            <ExamStats examId={exam.id} />
          ) : view === "photos" && (s === "published" || s === "closed") ? (
            <PhotoReview examId={exam.id} students={students} />
          ) : (
            <PaperEditor key={version} exam={exam} readOnly={s !== "paper_ready"} onSaved={apply} />
          )}
        </>
      )}
      {printing && exam.items && <PrintSheet exam={exam} onDone={donePrinting} />}
      {hasPaper && exam.items && (
        <p className="tc-muted">
          {t("Tổng điểm: {points} · {n} câu", {
            points: fmt(exam.items.reduce((n, it) => n + (it.points || 0), 0)),
            n: exam.items.length,
          })}
        </p>
      )}
    </div>
  );
}
