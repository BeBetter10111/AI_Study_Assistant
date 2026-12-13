import { useCallback, useEffect, useState } from "react";
import { getErrorMessage, schoolAdmin } from "../../services/api";
import "../teacher/teacher.css";

const AVATARS = ["🐱", "🐶", "🐰", "🦊", "🐼", "🐯", "🦁", "🐸", "🐵", "🐧", "🦄", "🐢"];
const randomPin = () => String(Math.floor(1000 + Math.random() * 9000));

// Login cards waiting to be printed: { [classId]: [{ studentId, name, avatar, pin }] }. A PIN is stored hashed on the
// server and cannot be read back, so the cards are kept on this page (and in sessionStorage, so a reload in the same
// tab keeps them) until the admin has printed them and presses "Xong"; closing the tab drops them.
const CARDS_KEY = "school_login_cards";
const loadCards = () => {
  try {
    return JSON.parse(sessionStorage.getItem(CARDS_KEY) || "{}") || {};
  } catch {
    return {};
  }
};

// Admin page of the primary school: teacher accounts, classes (one teacher each) and the pupils of each class.
export default function SchoolAdminPage() {
  const [tab, setTab] = useState("classes");
  const [teachers, setTeachers] = useState([]);
  const [classes, setClasses] = useState([]);
  const [message, setMessage] = useState(null);
  const [cards, setCards] = useState(loadCards);

  useEffect(() => {
    try {
      if (Object.keys(cards).length) sessionStorage.setItem(CARDS_KEY, JSON.stringify(cards));
      else sessionStorage.removeItem(CARDS_KEY);
    } catch {
      /* storage unavailable: the cards still live on this page */
    }
  }, [cards]);

  // One card per pupil (a new PIN replaces the old card); a card follows its pupil to another class.
  const cardActions = {
    add: (classId, card) =>
      setCards((all) => {
        const next = Object.fromEntries(
          Object.entries(all).map(([cid, list]) => [cid, list.filter((c) => c.studentId !== card.studentId)]),
        );
        next[classId] = [...(next[classId] || []), card];
        return Object.fromEntries(Object.entries(next).filter(([, list]) => list.length));
      }),
    drop: (studentId) =>
      setCards((all) =>
        Object.fromEntries(
          Object.entries(all)
            .map(([cid, list]) => [cid, list.filter((c) => c.studentId !== studentId)])
            .filter(([, list]) => list.length),
        ),
      ),
    move: (studentId, toClassId) =>
      setCards((all) => {
        const card = Object.values(all).flat().find((c) => c.studentId === studentId);
        if (!card) return all;
        const next = Object.fromEntries(
          Object.entries(all).map(([cid, list]) => [cid, list.filter((c) => c.studentId !== studentId)]),
        );
        next[toClassId] = [...(next[toClassId] || []), card];
        return Object.fromEntries(Object.entries(next).filter(([, list]) => list.length));
      }),
    clear: (classId) =>
      setCards((all) => Object.fromEntries(Object.entries(all).filter(([cid]) => cid !== classId))),
  };

  const refresh = useCallback(() => {
    schoolAdmin
      .listTeachers()
      .then((r) => setTeachers(r.data))
      .catch((err) => setMessage({ tone: "err", text: getErrorMessage(err, "Không tải được danh sách giáo viên.") }));
    schoolAdmin
      .listClasses()
      .then((r) => setClasses(r.data))
      .catch((err) => setMessage({ tone: "err", text: getErrorMessage(err, "Không tải được danh sách lớp.") }));
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const run = async (fn, ok) => {
    setMessage(null);
    try {
      const res = await fn();
      if (ok) setMessage({ tone: "ok", text: ok });
      refresh();
      return res;
    } catch (err) {
      setMessage({ tone: "err", text: getErrorMessage(err, "Không thực hiện được.") });
      return null;
    }
  };

  return (
    <div className="page page--wide">
      <div className="page-head">
        <h1 className="page-title">🏫 Trường học</h1>
        <p className="page-sub">
          Cấp tài khoản giáo viên, tạo lớp (mỗi lớp một giáo viên chủ nhiệm, tối đa 45 học sinh) và tài khoản học sinh.
        </p>
      </div>
      <div className="segmented" role="tablist" style={{ marginBottom: 16 }}>
        {[
          ["classes", "Lớp & học sinh"],
          ["teachers", "Giáo viên"],
        ].map(([key, label]) => (
          <button key={key} type="button" aria-pressed={tab === key} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </div>
      {message && (
        <p className={`note note--${message.tone}`} role={message.tone === "err" ? "alert" : "status"}>
          {message.text}
        </p>
      )}
      {tab === "teachers" ? (
        <Teachers teachers={teachers} run={run} />
      ) : (
        <Classes classes={classes} teachers={teachers} run={run} cards={cards} cardActions={cardActions} />
      )}
    </div>
  );
}

function Teachers({ teachers, run }) {
  const [form, setForm] = useState({ full_name: "", email: "", password: "" });
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));

  const create = async (e) => {
    e.preventDefault();
    const res = await run(() => schoolAdmin.createTeacher(form), `Đã tạo tài khoản cho ${form.full_name}.`);
    if (res) setForm({ full_name: "", email: "", password: "" });
  };

  return (
    <>
      <form className="card card-pad" onSubmit={create}>
        <h2 className="card-title">Thêm giáo viên</h2>
        <div className="form-grid">
          <label className="field">
            <span className="label">Họ và tên</span>
            <input className="input" value={form.full_name} onChange={set("full_name")} required maxLength={120} />
          </label>
          <label className="field">
            <span className="label">E-mail đăng nhập</span>
            <input className="input" type="email" value={form.email} onChange={set("email")} required />
          </label>
          <label className="field">
            <span className="label">Mật khẩu tạm</span>
            <input className="input" value={form.password} onChange={set("password")} required minLength={8} maxLength={72} />
            <span className="field-hint">Ít nhất 8 ký tự. Giáo viên nên đổi sau lần đăng nhập đầu.</span>
          </label>
        </div>
        <div className="actions">
          <button type="submit" className="btn btn--primary">Tạo tài khoản</button>
        </div>
      </form>
      <div className="card card-pad">
        <h2 className="card-title">Giáo viên ({teachers.length})</h2>
        <table className="coin-table tc-table">
          <thead>
            <tr>
              <th>Họ và tên</th>
              <th>E-mail</th>
              <th>Lớp chủ nhiệm</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {teachers.map((t) => (
              <tr key={t.id}>
                <td>{t.full_name}</td>
                <td>{t.email}</td>
                <td>{t.class_name || <span className="tc-muted">Chưa có lớp</span>}</td>
                <td className="tc-row-actions">
                  <button
                    type="button"
                    className="btn"
                    onClick={() => {
                      const pw = window.prompt(`Mật khẩu mới cho ${t.full_name} (ít nhất 8 ký tự):`);
                      if (pw) run(() => schoolAdmin.resetTeacherPassword(t.id, pw), "Đã đặt lại mật khẩu.");
                    }}
                  >
                    Đặt lại mật khẩu
                  </button>
                  <button
                    type="button"
                    className="btn btn--danger"
                    onClick={() =>
                      window.confirm(`Xóa tài khoản ${t.full_name}? Lớp sẽ chưa có giáo viên, đề và kết quả vẫn giữ.`) &&
                      run(() => schoolAdmin.deleteTeacher(t.id), "Đã xóa giáo viên.")
                    }
                  >
                    Xóa
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function Classes({ classes, teachers, run, cards, cardActions }) {
  const [form, setForm] = useState({ name: "", grade: "1", school_year: "", teacher_id: "" });
  const [openId, setOpenId] = useState(null);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const free = teachers.filter((t) => !t.class_id);

  const create = async (e) => {
    e.preventDefault();
    const res = await run(
      () => schoolAdmin.createClass({ ...form, grade: Number(form.grade), teacher_id: form.teacher_id || null }),
      `Đã tạo lớp ${form.name}.`,
    );
    if (res) setForm({ name: "", grade: form.grade, school_year: form.school_year, teacher_id: "" });
  };

  return (
    <>
      <form className="card card-pad" onSubmit={create}>
        <h2 className="card-title">Tạo lớp</h2>
        <div className="form-grid">
          <label className="field">
            <span className="label">Tên lớp</span>
            <input className="input" value={form.name} onChange={set("name")} required maxLength={60} placeholder="1A" />
          </label>
          <label className="field">
            <span className="label">Khối</span>
            <select className="input" value={form.grade} onChange={set("grade")}>
              {[1, 2, 3, 4, 5].map((g) => (
                <option key={g} value={g}>
                  Lớp {g}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span className="label">Năm học</span>
            <input className="input" value={form.school_year} onChange={set("school_year")} maxLength={16} placeholder="2026-2027" />
          </label>
          <label className="field">
            <span className="label">Giáo viên chủ nhiệm</span>
            <select className="input" value={form.teacher_id} onChange={set("teacher_id")}>
              <option value="">— Chưa phân công —</option>
              {free.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.full_name}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="actions">
          <button type="submit" className="btn btn--primary">Tạo lớp</button>
        </div>
      </form>
      {classes.map((c) => (
        <ClassCard
          key={c.id}
          cls={c}
          teachers={teachers}
          classes={classes}
          open={openId === c.id}
          onToggle={() => setOpenId(openId === c.id ? null : c.id)}
          run={run}
          cards={cards[c.id] || []}
          cardActions={cardActions}
        />
      ))}
    </>
  );
}

function ClassCard({ cls, teachers, classes, open, onToggle, run, cards, cardActions }) {
  const [detail, setDetail] = useState(null);
  const [pupil, setPupil] = useState({ name: "", avatar: AVATARS[0], pin: randomPin() });
  const [printing, setPrinting] = useState(false);

  const print = () => {
    setPrinting(true);
    // Let the "is-printing" mark reach the page before the print dialog opens; drop it afterwards.
    window.setTimeout(() => {
      window.print();
      setPrinting(false);
    }, 50);
  };

  const load = useCallback(() => {
    schoolAdmin.getClass(cls.id).then((r) => setDetail(r.data)).catch(() => setDetail(null));
  }, [cls.id]);

  useEffect(() => {
    if (open) load();
  }, [open, load, cls.student_count]);

  const choices = teachers.filter((t) => !t.class_id || t.class_id === cls.id);

  const addPupil = async (e) => {
    e.preventDefault();
    const res = await run(() => schoolAdmin.createStudent(cls.id, pupil), `Đã thêm ${pupil.name}.`);
    if (res) {
      cardActions.add(cls.id, { studentId: res.data?.id, name: pupil.name, avatar: pupil.avatar, pin: pupil.pin });
      setPupil({ name: "", avatar: AVATARS[(AVATARS.indexOf(pupil.avatar) + 1) % AVATARS.length], pin: randomPin() });
      load();
    }
  };

  return (
    <div className="card card-pad">
      <div className="tc-class-head">
        <div>
          <h2 className="card-title">
            Lớp {cls.name} <span className="tc-muted">· Khối {cls.grade}{cls.school_year ? ` · ${cls.school_year}` : ""}</span>
          </h2>
          <p className="tc-muted">
            Mã lớp: <b className="tc-code">{cls.join_code}</b> · {cls.student_count}/{cls.max_students} học sinh · GVCN:{" "}
            {cls.teacher ? cls.teacher.full_name : "chưa có"}
            {cards.length > 0 && ` · 🪪 ${cards.length} thẻ chờ in`}
          </p>
        </div>
        <button type="button" className="btn" onClick={onToggle}>
          {open ? "Thu gọn" : "Quản lý"}
        </button>
      </div>
      {open && (
        <>
          <div className="tc-inline">
            <label className="field">
              <span className="label">Giáo viên chủ nhiệm</span>
              <select
                className="input"
                value={cls.teacher?.id || ""}
                onChange={(e) =>
                  run(
                    () =>
                      schoolAdmin.updateClass(
                        cls.id,
                        e.target.value ? { teacher_id: e.target.value } : { unassign_teacher: true },
                      ),
                    "Đã cập nhật giáo viên chủ nhiệm.",
                  )
                }
              >
                <option value="">— Chưa phân công —</option>
                {choices.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.full_name}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              className="btn"
              onClick={() =>
                window.confirm("Tạo mã lớp mới? Các máy đang nhớ mã cũ sẽ phải nhập lại.") &&
                run(() => schoolAdmin.newClassCode(cls.id), "Đã đổi mã lớp.")
              }
            >
              Đổi mã lớp
            </button>
            <button
              type="button"
              className="btn btn--danger"
              onClick={() =>
                window.confirm(`Xóa lớp ${cls.name}? Các đề của lớp cũng bị xóa.`) &&
                run(() => schoolAdmin.deleteClass(cls.id), "Đã xóa lớp.")
              }
            >
              Xóa lớp
            </button>
          </div>

          <form className="tc-inline" onSubmit={addPupil}>
            <label className="field">
              <span className="label">Họ tên học sinh</span>
              <input className="input" value={pupil.name} onChange={(e) => setPupil({ ...pupil, name: e.target.value })} required maxLength={60} />
            </label>
            <label className="field">
              <span className="label">Hình đại diện</span>
              <select className="input" value={pupil.avatar} onChange={(e) => setPupil({ ...pupil, avatar: e.target.value })}>
                {AVATARS.map((a) => (
                  <option key={a} value={a}>
                    {a}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span className="label">Mã PIN (4 số)</span>
              <input
                className="input input--num"
                value={pupil.pin}
                onChange={(e) => setPupil({ ...pupil, pin: e.target.value.replace(/\D/g, "").slice(0, 4) })}
                required
                pattern="\d{4}"
              />
            </label>
            <button type="submit" className="btn btn--primary" disabled={cls.student_count >= cls.max_students}>
              Thêm học sinh
            </button>
          </form>

          {cards.length > 0 && (
            <div className="tc-cards">
              <p className="tc-muted">
                Thẻ đăng nhập (mã PIN chỉ xem được trên máy này cho tới khi bấm Xong):{" "}
                <button type="button" className="btn" onClick={print}>
                  🖨 In thẻ
                </button>{" "}
                <button
                  type="button"
                  className="btn"
                  onClick={() => window.confirm("Đã in xong? Sau khi ẩn sẽ không xem lại được các mã PIN này.") && cardActions.clear(cls.id)}
                >
                  Xong, ẩn thẻ
                </button>
              </p>
              <div className={`tc-card-grid${printing ? " is-printing" : ""}`}>
                {cards.map((c) => (
                  <div key={c.studentId || `${c.name}-${c.pin}`} className="tc-login-card">
                    <span className="tc-login-avatar">{c.avatar}</span>
                    <b>{c.name}</b>
                    <span>Lớp {cls.name} · Mã lớp {cls.join_code}</span>
                    <span>
                      PIN: <b>{c.pin}</b>
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          <table className="coin-table tc-table">
            <thead>
              <tr>
                <th>Học sinh</th>
                <th>Trạng thái</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {(detail?.students || []).map((s) => (
                <tr key={s.id}>
                  <td>
                    {s.avatar} {s.name}
                  </td>
                  <td>{s.locked ? <span className="badge badge--warn">Tạm khóa (sai PIN)</span> : ""}</td>
                  <td className="tc-row-actions">
                    <button
                      type="button"
                      className="btn"
                      onClick={async () => {
                        const pin = randomPin();
                        const res = await run(() => schoolAdmin.updateStudent(s.id, { pin }), `PIN mới của ${s.name}: ${pin}`);
                        if (res) cardActions.add(cls.id, { studentId: s.id, name: s.name, avatar: s.avatar, pin });
                      }}
                    >
                      Cấp PIN mới
                    </button>
                    <select
                      className="input tc-move"
                      value=""
                      onChange={(e) =>
                        e.target.value &&
                        (async (to) => {
                          const res = await run(() => schoolAdmin.updateStudent(s.id, { class_id: to }), `Đã chuyển ${s.name}.`);
                          if (res) cardActions.move(s.id, to);
                          load();
                        })(e.target.value)
                      }
                      aria-label="Chuyển lớp"
                    >
                      <option value="">Chuyển lớp…</option>
                      {classes
                        .filter((c) => c.id !== cls.id)
                        .map((c) => (
                          <option key={c.id} value={c.id}>
                            {c.name}
                          </option>
                        ))}
                    </select>
                    <button
                      type="button"
                      className="btn btn--danger"
                      onClick={() =>
                        window.confirm(`Xóa tài khoản của ${s.name}? Kết quả làm bài của em cũng bị xóa.`) &&
                        run(() => schoolAdmin.deleteStudent(s.id), "Đã xóa học sinh.").then((res) => {
                          if (res) cardActions.drop(s.id);
                          load();
                        })
                      }
                    >
                      Xóa
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}
