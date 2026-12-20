import { useCallback, useEffect, useState } from "react";
import ConfirmDialog from "../../components/ConfirmDialog";
import {
  createChild,
  deleteChild,
  getChildReport,
  getErrorMessage,
  listChildren,
  markChildAlertsSeen,
  setFamilyDevice,
  setupFamilyDevice,
  startChildSession,
  updateChild,
} from "../../services/api";
import { GRADES, SCHOOL_SERIES } from "../../utils/library";
import "./family.css";

import { useT } from "../../i18n/useT";
import { msg } from "../../i18n/language";
// Parents' page (Vietnamese: it is for Vietnamese parents of school children). Create child profiles, hand the
// device to a child, read what they did, and see safety alerts.
const AVATARS = ["🐱", "🐶", "🐰", "🦊", "🐼", "🐯", "🦁", "🐸", "🐵", "🐧", "🦄", "🐢"];
const LIMITS = [
  [0, msg("Không giới hạn")],
  [15, msg("15 phút")],
  [30, msg("30 phút")],
  [45, msg("45 phút")],
  [60, msg("1 giờ")],
  [90, msg("1 giờ 30 phút")],
  [120, msg("2 giờ")],
];
const EMPTY = { name: "", grade_level: "1", textbook_series: "", avatar: AVATARS[0], pin: "", daily_limit_min: "30" };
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
  const [editing, setEditing] = useState(null); // null | "new" | child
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

  const confirmDelete = async () => {
    const child = deleting;
    setDeleting(null);
    try {
      await deleteChild(child.id);
      if (reportOf?.id === child.id) setReportOf(null);
      await load();
    } catch (err) {
      setError(getErrorMessage(err, t("Không xóa được hồ sơ.")));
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
          {t("Tạo hồ sơ cho con, đặt giới hạn thời gian học mỗi ngày, xem con đã học gì và nhận cảnh báo an toàn.")}
        </p>
      </header>

      {error && <p className="note note--err">{error}</p>}
      {notice && <p className="note note--ok">{notice}</p>}

      {editing ? (
        <ChildForm
          child={editing === "new" ? null : editing}
          onCancel={() => setEditing(null)}
          onSaved={async () => {
            setEditing(null);
            await load();
          }}
        />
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
                </dl>
                <div className="fam-actions">
                  <button type="button" className="btn btn--primary" onClick={() => handTo(c)}>
                    {t("Cho con học trên máy này")}
                  </button>
                  <button type="button" className="btn" onClick={() => setReportOf(c)}>
                    {t("Xem báo cáo")}
                  </button>
                  <button type="button" className="btn" onClick={() => setEditing(c)}>
                    {t("Sửa")}
                  </button>
                  <button type="button" className="btn btn--danger" onClick={() => setDeleting(c)}>
                    {t("Xóa")}
                  </button>
                </div>
              </article>
            ))}
            <button type="button" className="card fam-add" onClick={() => setEditing("new")}>
              <span aria-hidden="true">＋</span>
              {t("Thêm hồ sơ cho con")}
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
          title={t("Xóa hồ sơ của {name}?", { name: deleting.name })}
          message={t("Toàn bộ lịch sử học, sao và báo cáo của con sẽ bị xóa. Không thể hoàn tác.")}
          confirmLabel={t("Xóa")}
          cancelLabel={t("Hủy")}
          danger
          onConfirm={confirmDelete}
          onCancel={() => setDeleting(null)}
        />
      )}
    </div>
  );
}

function ChildForm({ child, onCancel, onSaved }) {
  const t = useT();
  const [form, setForm] = useState(() =>
    child ? {
          name: child.name,
          grade_level: String(child.grade_level || 1),
          textbook_series: child.textbook_series || "",
          avatar: child.avatar || AVATARS[0],
          pin: "",
          daily_limit_min: String(child.daily_limit_min || 0),
        }
      : EMPTY
  );
  const [error, setError] = useState(null);
  const [saving, setSaving] = useState(false);
  const set = (field) => (e) => setForm((f) => ({ ...f, [field]: e.target.value }));

  const save = async (e) => {
    e.preventDefault();
    if (!form.name.trim()) return setError(t("Hãy nhập tên của con."));
    if ((!child || form.pin) && !/^\d{4}$/.test(form.pin)) return setError(t("Mã PIN gồm đúng 4 chữ số."));
    setSaving(true);
    setError(null);
    const body = {
      name: form.name.trim(),
      grade_level: Number(form.grade_level),
      textbook_series: form.textbook_series || null,
      avatar: form.avatar,
      daily_limit_min: Number(form.daily_limit_min),
    };
    if (form.pin) body.pin = form.pin;
    try {
      if (child) await updateChild(child.id, body);
      else await createChild(body);
      await onSaved();
    } catch (err) {
      setError(getErrorMessage(err, t("Không lưu được.")));
    } finally {
      setSaving(false);
    }
  };

  return (
    <form className="card card-pad fam-form" onSubmit={save}>
      <h2 className="card-title">{child ? t("Sửa hồ sơ của {name}", { name: child.name }) : t("Thêm hồ sơ cho con")}</h2>

      <div className="field">
        <span className="label">{t("Hình đại diện")}</span>
        <div className="fam-avatars" role="radiogroup" aria-label={t("Hình đại diện")}>
          {AVATARS.map((a) => (
            <button
              key={a}
              type="button"
              role="radio"
              aria-checked={form.avatar === a}
              className={`fam-avatar-pick${form.avatar === a ? " is-on" : ""}`}
              onClick={() => setForm((f) => ({ ...f, avatar: a }))}
            >
              {a}
            </button>
          ))}
        </div>
      </div>

      <div className="form-grid">
        <label className="field">
          <span className="label">{t("Tên của con")}</span>
          <input className="input" value={form.name} onChange={set("name")} maxLength={60} placeholder={t("Ví dụ: Bé An")} />
        </label>
        <label className="field">
          <span className="label">{t("Lớp")}</span>
          <select className="input" value={form.grade_level} onChange={set("grade_level")}>
            {GRADES.map((g) => (
              <option key={g} value={g}>
                {t("Lớp")} {g}
                {g <= 5 ? t(" (tiểu học)") : g <= 9 ? t(" (THCS)") : t(" (THPT)")}
              </option>
            ))}
          </select>
          {Number(form.grade_level) > 5 && (
            <span className="field-hint">{t("Từ lớp 6, con dùng giao diện đầy đủ (vẫn có lọc an toàn và gợi ý từng bước).")}</span>
          )}
        </label>
        <label className="field">
          <span className="label">{t("Bộ sách ở trường")}</span>
          <select className="input" value={form.textbook_series} onChange={set("textbook_series")}>
            <option value="">{t("Không rõ / bộ nào cũng được")}</option>
            {SCHOOL_SERIES.map(([k, name]) => (
              <option key={k} value={k}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="label">{t("Thời gian học tối đa mỗi ngày")}</span>
          <select className="input" value={form.daily_limit_min} onChange={set("daily_limit_min")}>
            {LIMITS.map(([v, label]) => (
              <option key={v} value={v}>
                {t(label)}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="label">{child ? t("Mã PIN mới (để trống nếu giữ nguyên)") : t("Mã PIN 4 số để con đăng nhập")}</span>
          <input
            className="input"
            value={form.pin}
            onChange={(e) => setForm((f) => ({ ...f, pin: e.target.value.replace(/\D/g, "").slice(0, 4) }))}
            inputMode="numeric"
            autoComplete="off"
            placeholder="••••"
          />
          <span className="field-hint">{t("Đặt lại mã PIN cũng mở khóa hồ sơ nếu con nhập sai nhiều lần.")}</span>
        </label>
      </div>

      {error && <p className="note note--err">{error}</p>}
      <div className="fam-actions">
        <button type="submit" className="btn btn--primary" disabled={saving}>
          {saving ? t("Đang lưu…") : child ? t("Lưu") : t("Tạo hồ sơ")}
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
