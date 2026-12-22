import { useCallback, useEffect, useState } from "react";
import ConfirmDialog from "../../components/ConfirmDialog";
import {
  classProfiles,
  getChildReport,
  getErrorMessage,
  listChildren,
  markChildAlertsSeen,
  setFamilyDevice,
  setupFamilyDevice,
  linkChild,
  startChildSession,
  unlinkChild,
  updateChild,
} from "../../services/api";
import { SCHOOL_SERIES } from "../../utils/library";
import "./family.css";

import { useT } from "../../i18n/useT";
import { msg } from "../../i18n/language";
// Parents' page (Vietnamese: it is for Vietnamese parents of school children). Link the pupil account the school
// made for the child (class code + the child's PIN), set a daily limit, hand the device to the child, read what they
// did, and see safety alerts. Name, class and PIN are managed by the school.
const LIMITS = [
  [0, msg("Không giới hạn")],
  [15, msg("15 phút")],
  [30, msg("30 phút")],
  [45, msg("45 phút")],
  [60, msg("1 giờ")],
  [90, msg("1 giờ 30 phút")],
  [120, msg("2 giờ")],
];
const WEEKDAY = ["CN", "T2", "T3", "T4", "T5", "T6", "T7"];

const limitLabel = (t, m) =>
  m ? t(LIMITS.find(([v]) => v === m)?.[1] || "{m} phút", { m }) : t("Không giới hạn");
const when = (iso) =>
  iso ? new Date(iso).toLocaleString("vi-VN", { hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit" }) : "";

export default function FamilyPage({ onHandToChild }) {
  const t = useT();
  const [children, setChildren] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [editing, setEditing] = useState(null); // null | "link" | child (daily limit)
  const [reportOf, setReportOf] = useState(null);
  const [deleting, setDeleting] = useState(null);

  const load = useCallback(async () => {
    try {
      const res = await listChildren();
      setChildren(res.data);
    } catch (err) {
      setError(getErrorMessage(err, t("Không tải được danh sách con.")));
      setChildren([]);
    }
  }, [t]);

  useEffect(() => {
    load();
  }, [load]);

  const handTo = async (child) => {
    setError(null);
    try {
      const res = await startChildSession(child.id);
      setFamilyDevice(res.data.device_token);
      onHandToChild(child, res.data.access_token);
    } catch (err) {
      setError(getErrorMessage(err, t("Không chuyển sang tài khoản của con được.")));
    }
  };

  const setupDevice = async () => {
    setError(null);
    try {
      const res = await setupFamilyDevice();
      setFamilyDevice(res.data.device_token);
      setNotice(t("Đã cài máy này. Khi bố mẹ đăng xuất, màn hình sẽ hỏi “Ai đang học?” để con chọn hình và nhập mã PIN."));
    } catch (err) {
      setError(getErrorMessage(err, t("Không cài được máy này.")));
    }
  };

  const confirmUnlink = async () => {
    const child = deleting;
    setDeleting(null);
    try {
      await unlinkChild(child.id);
      if (reportOf?.id === child.id) setReportOf(null);
      await load();
    } catch (err) {
      setError(getErrorMessage(err, t("Không hủy liên kết được.")));
    }
  };

  if (reportOf) {
    return <ChildReport child={reportOf} onBack={() => { setReportOf(null); load(); }} onHandTo={handTo} />;
  }

  return (
    <div className="page">
      <header className="page-head">
        <h1 className="page-title">{t("Gia đình")}</h1>
        <p className="page-sub">
          {t("Liên kết tài khoản nhà trường đã tạo cho con, đặt giới hạn thời gian học mỗi ngày, xem con đã học gì và nhận cảnh báo an toàn.")}
        </p>
      </header>

      {error && <p className="note note--err">{error}</p>}
      {notice && <p className="note note--ok">{notice}</p>}

      {editing ? (
        editing === "link" ? (
          <LinkChildForm
            onCancel={() => setEditing(null)}
            onLinked={async (child) => {
              setEditing(null);
              setNotice(t("Đã liên kết với tài khoản của {name}.", { name: child.name }));
              await load();
            }}
          />
        ) : (
          <LimitForm
            child={editing}
            onCancel={() => setEditing(null)}
            onSaved={async () => {
              setEditing(null);
              await load();
            }}
          />
        )
      ) : (
        <>
          <div className="fam-grid">
            {children === null && <p className="page-sub">{t("Đang tải…")}</p>}
            {children?.map((c) => (
              <article key={c.id} className="card card-pad fam-child">
                <div className="fam-child-head">
                  <span className="fam-avatar" aria-hidden="true">
                    {c.avatar || "🧒"}
                  </span>
                  <div>
                    <h2 className="card-title">{c.name}</h2>
                    <p className="card-sub">
                      {t("Lớp")} {c.grade_level}
                      {c.textbook_series && ` · ${SCHOOL_SERIES.find(([k]) => k === c.textbook_series)?.[1] || ""}`}
                    </p>
                  </div>
                  {c.unread_alerts > 0 && (
                    <span className="badge badge--err fam-alert-badge">⚠️ {t("{n} cảnh báo", { n: c.unread_alerts })}</span>
                  )}
                </div>
                <dl className="fam-today">
                  <div>
                    <dt>{t("Hôm nay")}</dt>
                    <dd>
                      {t("{n} phút", { n: c.today.minutes })}
                      {c.daily_limit_min ? <small> / {c.daily_limit_min}</small> : null}
                    </dd>
                  </div>
                  <div>
                    <dt>{t("Câu hỏi")}</dt>
                    <dd>{c.today.questions}</dd>
                  </div>
                  <div>
                    <dt>{t("Làm đúng")}</dt>
                    <dd>{c.today.correct}</dd>
                  </div>
                  <div>
                    <dt>{t("Sao")}</dt>
                    <dd>⭐ {c.stars}</dd>
                  </div>
                  <div>
                    <dt>{t("Chuỗi ngày học")}</dt>
                    <dd>🔥 {t("{n} ngày", { n: c.streak || 0 })}</dd>
                  </div>
                </dl>
                {c.badges?.length > 0 && (
                  <p className="fam-badges" title={t("Huy hiệu con đã nhận")}>
                    {c.badges.join(" · ")}
                  </p>
                )}
                <div className="fam-actions">
                  <button type="button" className="btn btn--primary" onClick={() => handTo(c)}>
                    {t("Cho con học trên máy này")}
                  </button>
                  <button type="button" className="btn" onClick={() => setReportOf(c)}>
                    {t("Xem báo cáo")}
                  </button>
                  <button type="button" className="btn" onClick={() => setEditing(c)}>
                    {t("Giới hạn thời gian")}
                  </button>
                  <button type="button" className="btn btn--danger" onClick={() => setDeleting(c)}>
                    {t("Hủy liên kết")}
                  </button>
                </div>
              </article>
            ))}
            <button type="button" className="card fam-add" onClick={() => { setNotice(null); setEditing("link"); }}>
              <span aria-hidden="true">＋</span>
              {t("Liên kết tài khoản của con")}
            </button>
          </div>

          <section className="card card-pad fam-device">
            <h2 className="card-title">{t("Máy dùng chung trong nhà")}</h2>
            <p className="card-sub">
              {t("Cài máy tính / máy tính bảng này để con tự đăng nhập bằng hình đại diện và mã PIN 4 số, không cần email hay mật khẩu. Để quay về tài khoản bố mẹ, màn hình của con sẽ hỏi mật khẩu của bố mẹ.")}
            </p>
            <button type="button" className="btn" onClick={setupDevice}>
              {t("Cài máy này cho con tự đăng nhập")}
            </button>
          </section>
        </>
      )}

      {deleting && (
        <ConfirmDialog
          title={t("Hủy liên kết với {name}?", { name: deleting.name })}
          message={t("Bố mẹ sẽ không xem được báo cáo của con nữa. Tài khoản và kết quả học của con ở trường vẫn được giữ; có thể liên kết lại bằng mã lớp và mã PIN.")}
          confirmLabel={t("Hủy liên kết")}
          cancelLabel={t("Không")}
          danger
          onConfirm={confirmUnlink}
          onCancel={() => setDeleting(null)}
        />
      )}
    </div>
  );
}

// Link the child's school account: the class code from the teacher, then the child's name, then the child's PIN.
function LinkChildForm({ onCancel, onLinked }) {
  const t = useT();
  const [code, setCode] = useState("");
  const [klass, setKlass] = useState(null); // {class_name, class_code, students}
  const [student, setStudent] = useState(null);
  const [pin, setPin] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  const findClass = async (e) => {
    e.preventDefault();
    if (code.trim().length < 4) return setError(t("Hãy nhập mã lớp cô giáo đã gửi."));
    setBusy(true);
    setError(null);
    try {
      const res = await classProfiles(code.trim().toUpperCase());
      setKlass(res.data);
      setStudent(null);
    } catch (err) {
      setError(getErrorMessage(err, t("Mã lớp chưa đúng.")));
    } finally {
      setBusy(false);
    }
  };

  const link = async (e) => {
    e.preventDefault();
    if (!student) return setError(t("Hãy chọn tên của con."));
    if (!/^\d{4}$/.test(pin)) return setError(t("Mã PIN gồm đúng 4 chữ số."));
    setBusy(true);
    setError(null);
    try {
      const res = await linkChild(klass.class_code, student.id, pin);
      await onLinked(res.data);
    } catch (err) {
      setPin("");
      setError(getErrorMessage(err, t("Không liên kết được.")));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="card card-pad fam-form" onSubmit={klass ? link : findClass}>
      <h2 className="card-title">{t("Liên kết tài khoản của con")}</h2>
      <p className="card-sub">
        {t("Nhà trường đã tạo tài khoản cho con. Bố mẹ nhập mã lớp, chọn tên con và nhập mã PIN con dùng để vào lớp.")}
      </p>

      <label className="field">
        <span className="label">{t("Mã lớp")}</span>
        <input
          className="input"
          value={code}
          onChange={(e) => {
            setCode(e.target.value.toUpperCase());
            setKlass(null);
          }}
          maxLength={12}
          autoComplete="off"
          placeholder={t("Ví dụ: K7M2QX")}
        />
      </label>

      {klass && (
        <>
          <div className="field">
            <span className="label">{t("Lớp {name}: chọn tên của con", { name: klass.class_name })}</span>
            {klass.students.length === 0 ? (
              <p className="field-hint">{t("Lớp này chưa có học sinh.")}</p>
            ) : (
              <div className="fam-avatars" role="radiogroup" aria-label={t("Chọn tên của con")}>
                {klass.students.map((s) => (
                  <button
                    key={s.id}
                    type="button"
                    role="radio"
                    aria-checked={student?.id === s.id}
                    className={`fam-avatar-pick fam-student-pick${student?.id === s.id ? " is-on" : ""}`}
                    onClick={() => setStudent(s)}
                  >
                    {s.avatar || "🧒"} {s.name}
                  </button>
                ))}
              </div>
            )}
          </div>
          <label className="field">
            <span className="label">{t("Mã PIN 4 số của con")}</span>
            <input
              className="input"
              value={pin}
              onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 4))}
              inputMode="numeric"
              autoComplete="off"
              placeholder="••••"
            />
            <span className="field-hint">{t("Nếu quên mã PIN, hãy hỏi cô giáo hoặc nhà trường.")}</span>
          </label>
        </>
      )}

      {error && <p className="note note--err">{error}</p>}
      <div className="fam-actions">
        <button type="submit" className="btn btn--primary" disabled={busy}>
          {busy ? t("Đang kiểm tra…") : klass ? t("Liên kết") : t("Tìm lớp")}
        </button>
        <button type="button" className="btn" onClick={onCancel}>
          {t("Hủy")}
        </button>
      </div>
    </form>
  );
}

function LimitForm({ child, onCancel, onSaved }) {
  const t = useT();
  const [limit, setLimit] = useState(String(child.daily_limit_min || 0));
  const [error, setError] = useState(null);
  const [saving, setSaving] = useState(false);

  const save = async (e) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await updateChild(child.id, { daily_limit_min: Number(limit) });
      await onSaved();
    } catch (err) {
      setError(getErrorMessage(err, t("Không lưu được.")));
    } finally {
      setSaving(false);
    }
  };

  return (
    <form className="card card-pad fam-form" onSubmit={save}>
      <h2 className="card-title">{t("Giới hạn thời gian của {name}", { name: child.name })}</h2>
      <label className="field">
        <span className="label">{t("Thời gian học tối đa mỗi ngày")}</span>
        <select className="input" value={limit} onChange={(e) => setLimit(e.target.value)}>
          {LIMITS.map(([v, label]) => (
            <option key={v} value={v}>
              {t(label)}
            </option>
          ))}
        </select>
      </label>
      {error && <p className="note note--err">{error}</p>}
      <div className="fam-actions">
        <button type="submit" className="btn btn--primary" disabled={saving}>
          {saving ? t("Đang lưu…") : t("Lưu")}
        </button>
        <button type="button" className="btn" onClick={onCancel}>
          {t("Hủy")}
        </button>
      </div>
    </form>
  );
}

function ChildReport({ child, onBack, onHandTo }) {
  const t = useT();
  const [report, setReport] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(() => {
    getChildReport(child.id, 7)
      .then((res) => setReport(res.data))
      .catch((err) => setError(getErrorMessage(err, t("Không tải được báo cáo."))));
  }, [child.id, t]);

  useEffect(() => {
    load();
  }, [load]);

  const markSeen = async () => {
    try {
      await markChildAlertsSeen(child.id);
      load();
    } catch (err) {
      setError(getErrorMessage(err, t("Không cập nhật được.")));
    }
  };

  const maxMinutes = Math.max(10, ...(report?.days || []).map((d) => d.minutes));
  const totals = (report?.days || []).reduce(
    (tp, d) => ({ minutes: tp.minutes + d.minutes, questions: tp.questions + d.questions, correct: tp.correct + d.correct }),
    { minutes: 0, questions: 0, correct: 0 }
  );
  const unread = (report?.alerts || []).filter((a) => !a.seen).length;

  return (
    <div className="page">
      <header className="page-head">
        <button type="button" className="btn fam-back" onClick={onBack}>
          {t("← Gia đình")}
        </button>
        <h1 className="page-title">
          <span aria-hidden="true">{child.avatar}</span> {t("Báo cáo của")} {child.name}
        </h1>
        <p className="page-sub">{t("7 ngày gần nhất · Lớp {grade} · Giới hạn: {limit}", {
            grade: child.grade_level,
            limit: limitLabel(t, child.daily_limit_min),
          })}</p>
      </header>

      {error && <p className="note note--err">{error}</p>}
      {!report && !error && <p className="page-sub">{t("Đang tải…")}</p>}

      {report && (
        <>
          {report.alerts.length > 0 && (
            <section className={`card card-pad fam-alerts${unread ? " has-unread" : ""}`}>
              <div className="fam-section-head">
                <h2 className="card-title">{t("⚠️ Cảnh báo an toàn")}</h2>
                {unread > 0 && (
                  <button type="button" className="btn" onClick={markSeen}>
                    {t("Đánh dấu đã xem")}
                  </button>
                )}
              </div>
              <p className="card-sub">
                {t("Để bảo vệ sự riêng tư của con, nội dung con gửi không được lưu — chỉ có loại cảnh báo và thời điểm. Hãy dành thời gian hỏi han, lắng nghe con. Khi cần, gọi Tổng đài quốc gia bảo vệ trẻ em")} <b>111</b> {t("(miễn phí, 24/7).")}
              </p>
              <ul className="fam-alert-list">
                {report.alerts.map((a) => (
                  <li key={a.id} className={`${a.serious ? "is-serious" : ""}${a.seen ? " is-seen" : ""}`}>
                    <span>{a.label}</span>
                    <time>{when(a.at)}</time>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <section className="card card-pad">
            <h2 className="card-title">{t("Thời gian học")}</h2>
            <p className="card-sub">
              {t("Tổng 7 ngày: {minutes} phút · {questions} câu hỏi · {correct} bài làm đúng · ⭐ {stars} sao", {
                ...totals,
                stars: report.child.stars,
              })}
            </p>
            <div className="fam-chart" role="img" aria-label={t("Số phút học mỗi ngày trong 7 ngày gần nhất")}>
              {report.days.map((d) => {
                const date = new Date(`${d.day}T00:00:00`);
                return (
                  <div key={d.day} className="fam-bar-col" title={t("{minutes} phút · {questions} câu hỏi · {correct} đúng", d)}>
                    <span className="fam-bar-value">{d.minutes || ""}</span>
                    <div className="fam-bar" style={{ height: `${(d.minutes / maxMinutes) * 100}%` }} />
                    <span className="fam-bar-label">
                      {WEEKDAY[date.getDay()]}
                      <small>{date.getDate()}/{date.getMonth() + 1}</small>
                    </span>
                  </div>
                );
              })}
            </div>
            <table className="fam-table">
              <thead>
                <tr>
                  <th>{t("Ngày")}</th>
                  <th>{t("Phút")}</th>
                  <th>{t("Câu hỏi")}</th>
                  <th>{t("Gợi ý")}</th>
                  <th>{t("Làm đúng")}</th>
                </tr>
              </thead>
              <tbody>
                {[...report.days].reverse().map((d) => (
                  <tr key={d.day}>
                    <td>{new Date(`${d.day}T00:00:00`).toLocaleDateString("vi-VN")}</td>
                    <td>{d.minutes}</td>
                    <td>{d.questions}</td>
                    <td>{d.hints}</td>
                    <td>{d.correct}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <SkillsSection skills={report.skills} />

          <section className="card card-pad">
            <h2 className="card-title">{t("Con đã hỏi gì")}</h2>
            {report.recent_questions.length === 0 ? (
              <p className="card-sub">{t("Chưa có câu hỏi nào.")}</p>
            ) : (
              <ul className="fam-questions">
                {report.recent_questions.map((q, i) => (
                  <li key={i}>
                    <span>{q.text}</span>
                    <time>{when(q.at)}</time>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <div className="fam-actions">
            <button type="button" className="btn btn--primary" onClick={() => onHandTo(child)}>
              {t("Cho con học trên máy này")}
            </button>
          </div>
        </>
      )}
    </div>
  );
}

const STATUS = {
  weak: { label: msg("Cần luyện thêm"), badge: "badge--err" },
  learning: { label: msg("Đang học"), badge: "badge--warn" },
  strong: { label: msg("Làm tốt"), badge: "badge--ok" },
};

// Mức thành thạo (Elo, app/kids/elo.py): the share of the topic's questions the child is expected to get right now,
// estimated from every answer so far (not only this week) and taking each question's difficulty into account.
const MASTERY = {
  weak: msg("Chưa vững"),
  learning: msg("Đang tiến bộ"),
  strong: msg("Thành thạo"),
};
const MASTERY_HELP = msg(
  "Ước tính từ mọi bài con đã làm ở phần này (không chỉ tuần này), có tính đến câu khó hay dễ: con sẽ làm đúng khoảng bao nhiêu phần trăm các câu của phần này nếu làm ngay bây giờ.",
);

const TREND = {
  up: { icon: "↑", text: msg("Tiến bộ so với tuần trước"), cls: "is-up" },
  down: { icon: "↓", text: msg("Kém hơn tuần trước"), cls: "is-down" },
  steady: { icon: "→", text: msg("Giữ như tuần trước"), cls: "" },
  new: { icon: "", text: "", cls: "" },
};

// Skills from worksheets, review cards, nhẩm nhanh and Tiếng Việt (app/kids/skill_report.py): what the child does well,
// which mistake keeps coming back, and a tip a parent can use at home.
function SkillsSection({ skills }) {
  const t = useT();
  if (!skills) return null;
  const { cards } = skills;
  return (
    <section className="card card-pad">
      <h2 className="card-title">{t("Kỹ năng toán và tiếng Việt")}</h2>
      <p className="card-sub">
        {skills.answered > 0
          ? t("7 ngày qua: con làm {answered} bài, đúng {correct} bài.", skills)
          : t("7 ngày qua con chưa làm bài toán hay bài tiếng Việt nào.")}
        {cards.total > 0 &&
          " " +
            t("Thẻ ghi nhớ: đã thuộc {mastered}/{total} thẻ, ôn {reviewed} lượt, hôm nay cần ôn {due_today} thẻ.", cards)}
      </p>

      <ul className="fam-highlights">
        {skills.highlights.map((h, i) => (
          <li key={i}>{h}</li>
        ))}
      </ul>

      {skills.skills.length > 0 && (
        <ul className="fam-skills">
          {skills.skills.map((s) => {
            const status = STATUS[s.status] || STATUS.learning;
            const trend = TREND[s.trend] || TREND.new;
            return (
              <li key={s.skill} className="fam-skill">
                <div className="fam-skill-head">
                  <span className="fam-skill-name">{s.label}</span>
                  <span className={`badge ${status.badge}`}>{t(status.label)}</span>
                </div>
                <div className="fam-skill-bar" role="img" aria-label={t("{n}% bài đúng", { n: s.accuracy })}>
                  <div className={`fam-skill-fill fam-skill-fill--${s.status}`} style={{ width: `${s.accuracy}%` }} />
                </div>
                <div className="fam-skill-meta">
                  <span>
                    {s.correct}/{s.answered} bài đúng ({s.accuracy}%)
                  </span>
                  {trend.icon && (
                    <span className={`fam-skill-trend ${trend.cls}`} title={t(trend.text)}>
                      {trend.icon} {s.previous_accuracy != null ? t("tuần trước {n}%", { n: s.previous_accuracy }) : ""}
                    </span>
                  )}
                </div>
                {s.mastery && (
                  <div className="fam-mastery" title={t(MASTERY_HELP)}>
                    <span className="fam-mastery-label">{t("Mức thành thạo")}</span>
                    <span className={`fam-mastery-dots fam-mastery--${s.mastery.level}`} aria-hidden="true">
                      {[20, 40, 60, 80, 100].map((step) => (
                        <span key={step} className={s.mastery.percent >= step - 10 ? "is-on" : ""} />
                      ))}
                    </span>
                    <span className="fam-mastery-text">
                      {t(MASTERY[s.mastery.level] || "")} · {t("khoảng {n}%", { n: s.mastery.percent })}
                      <span className="fam-mastery-from"> {t("(từ {n} bài)", { n: s.mastery.answers })}</span>
                    </span>
                  </div>
                )}
                {s.top_mistake && s.status !== "strong" && (
                  <p className="fam-skill-mistake">
                    {t("Lỗi hay gặp:")} <b>{s.top_mistake.label}</b> ({s.top_mistake.count} lần)
                    {s.top_mistake.tip && <span className="fam-skill-tip">💡 {s.top_mistake.tip}</span>}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
