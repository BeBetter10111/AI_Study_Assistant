import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useT } from "../../i18n/useT";
import { getErrorMessage, schoolAdmin } from "../../services/api";
import "../teacher/teacher.css";

const AVATARS = ["🐱", "🐶", "🐰", "🦊", "🐼", "🐯", "🦁", "🐸", "🐵", "🐧", "🦄", "🐢"];
const MEDALS = ["🥇", "🥈", "🥉"];
const randomPin = () => String(Math.floor(1000 + Math.random() * 9000));
const fold = (s) => (s || "").toLowerCase().replace(/đ/g, "d").normalize("NFD").replace(/[̀-ͯ]/g, "");
const fmt = (n) =>
  n === null || n === undefined ? "–" : Number(n).toLocaleString("vi-VN", { maximumFractionDigits: 2 });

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

// Admin page of the primary school: classes and pupils (with a search over every class), the semester ranking, and
// teacher accounts.
export default function SchoolAdminPage() {
  const t = useT();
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
  const cardActions = useMemo(() => {
    const without = (all, studentId) =>
      Object.fromEntries(
        Object.entries(all).map(([cid, list]) => [cid, list.filter((c) => c.studentId !== studentId)]),
      );
    const tidy = (all) => Object.fromEntries(Object.entries(all).filter(([, list]) => list.length));
    return {
      add: (classId, card) =>
        setCards((all) => {
          const next = without(all, card.studentId);
          next[classId] = [...(next[classId] || []), card];
          return tidy(next);
        }),
      drop: (studentId) => setCards((all) => tidy(without(all, studentId))),
      move: (studentId, toClassId) =>
        setCards((all) => {
          const card = Object.values(all)
            .flat()
            .find((c) => c.studentId === studentId);
          if (!card) return all;
          const next = without(all, studentId);
          next[toClassId] = [...(next[toClassId] || []), card];
          return tidy(next);
        }),
      clear: (classId) => setCards((all) => Object.fromEntries(Object.entries(all).filter(([cid]) => cid !== classId))),
    };
  }, []);

  const refresh = useCallback(() => {
    schoolAdmin
      .listTeachers()
      .then((r) => setTeachers(r.data))
      .catch((err) =>
        setMessage({ tone: "err", text: getErrorMessage(err, t("Không tải được danh sách giáo viên.")) }),
      );
    schoolAdmin
      .listClasses()
      .then((r) => setClasses(r.data))
      .catch((err) => setMessage({ tone: "err", text: getErrorMessage(err, t("Không tải được danh sách lớp.")) }));
  }, [t]);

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
      setMessage({ tone: "err", text: getErrorMessage(err, t("Không thực hiện được.")) });
      return null;
    }
  };

  return (
    <div className="page page--wide">
      <div className="page-head">
        <h1 className="page-title">🏫 {t("Trường học")}</h1>
        <p className="page-sub">
          {t(
            "Cấp tài khoản giáo viên, tạo lớp (mỗi lớp một giáo viên chủ nhiệm, tối đa 45 học sinh) và tài khoản học sinh.",
          )}
        </p>
      </div>
      <div className="segmented" role="tablist" style={{ marginBottom: 16 }}>
        {[
          ["classes", t("Lớp & học sinh")],
          ["ranking", t("Xếp hạng")],
          ["teachers", t("Giáo viên")],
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
      {tab === "teachers" && <Teachers teachers={teachers} run={run} />}
      {tab === "ranking" && <Ranking classes={classes} />}
      {tab === "classes" && (
        <Classes classes={classes} teachers={teachers} run={run} cards={cards} cardActions={cardActions} />
      )}
    </div>
  );
}

function Teachers({ teachers, run }) {
  const t = useT();
  const [form, setForm] = useState({ full_name: "", email: "", password: "" });
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));

  const create = async (e) => {
    e.preventDefault();
    const res = await run(
      () => schoolAdmin.createTeacher(form),
      t("Đã tạo tài khoản cho {name}.", { name: form.full_name }),
    );
    if (res) setForm({ full_name: "", email: "", password: "" });
  };

  return (
    <>
      <form className="card card-pad" onSubmit={create}>
        <h2 className="card-title">{t("Thêm giáo viên")}</h2>
        <div className="form-grid">
          <label className="field">
            <span className="label">{t("Họ và tên")}</span>
            <input className="input" value={form.full_name} onChange={set("full_name")} required maxLength={120} />
          </label>
          <label className="field">
            <span className="label">{t("E-mail đăng nhập")}</span>
            <input className="input" type="email" value={form.email} onChange={set("email")} required />
          </label>
          <label className="field">
            <span className="label">{t("Mật khẩu tạm")}</span>
            <input
              className="input"
              value={form.password}
              onChange={set("password")}
              required
              minLength={8}
              maxLength={72}
            />
            <span className="field-hint">{t("Ít nhất 8 ký tự. Giáo viên nên đổi sau lần đăng nhập đầu.")}</span>
          </label>
        </div>
        <div className="actions">
          <button type="submit" className="btn btn--primary">
            {t("Tạo tài khoản")}
          </button>
        </div>
      </form>
      <div className="card card-pad">
        <h2 className="card-title">
          {t("Giáo viên")} ({teachers.length})
        </h2>
        <div className="tc-scroll">
          <table className="coin-table tc-table">
            <thead>
              <tr>
                <th>{t("Họ và tên")}</th>
                <th>E-mail</th>
                <th>{t("Lớp chủ nhiệm")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {teachers.map((tc) => (
                <tr key={tc.id}>
                  <td>{tc.full_name}</td>
                  <td>{tc.email}</td>
                  <td>{tc.class_name || <span className="tc-muted">{t("Chưa có lớp")}</span>}</td>
                  <td className="tc-actions-cell">
                    <div className="tc-row-actions">
                      <button
                        type="button"
                        className="btn btn--sm"
                        onClick={() => {
                          const pw = window.prompt(
                            t("Mật khẩu mới cho {name} (ít nhất 8 ký tự):", { name: tc.full_name }),
                          );
                          if (pw) run(() => schoolAdmin.resetTeacherPassword(tc.id, pw), t("Đã đặt lại mật khẩu."));
                        }}
                      >
                        {t("Đặt lại mật khẩu")}
                      </button>
                      <button
                        type="button"
                        className="btn btn--sm btn--danger"
                        onClick={() =>
                          window.confirm(
                            t("Xóa tài khoản {name}? Lớp sẽ chưa có giáo viên, đề và kết quả vẫn giữ.", {
                              name: tc.full_name,
                            }),
                          ) && run(() => schoolAdmin.deleteTeacher(tc.id), t("Đã xóa giáo viên."))
                        }
                      >
                        {t("Xóa")}
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}

// --- classes and pupils ----------------------------------------------------------------------------------------------
const SORTS = {
  name: (a, b) => a.grade - b.grade || a.name.localeCompare(b.name, "vi"),
  year: (a, b) => (b.school_year || "").localeCompare(a.school_year || "") || SORTS.name(a, b),
  size: (a, b) => b.student_count - a.student_count || SORTS.name(a, b),
  teacher: (a, b) => (a.teacher?.full_name || "~").localeCompare(b.teacher?.full_name || "~", "vi") || SORTS.name(a, b),
};

function Classes({ classes, teachers, run, cards, cardActions }) {
  const t = useT();
  const [query, setQuery] = useState("");
  const [grade, setGrade] = useState("");
  const [year, setYear] = useState("");
  const [sort, setSort] = useState("name");
  const [creating, setCreating] = useState(false);
  const [openId, setOpenId] = useState(null);
  const [focus, setFocus] = useState(null); // pupil to scroll to after opening their class from the search

  const years = useMemo(
    () => [...new Set(classes.map((c) => c.school_year).filter(Boolean))].sort().reverse(),
    [classes],
  );
  const shown = useMemo(
    () =>
      classes
        .filter((c) => (!grade || String(c.grade) === grade) && (!year || c.school_year === year))
        .sort(SORTS[sort]),
    [classes, grade, year, sort],
  );

  const openPupil = (classId, studentId) => {
    setQuery("");
    setGrade("");
    setYear("");
    setOpenId(classId);
    setFocus(studentId);
  };

  const sortHead = (key, label) => (
    <th>
      <button type="button" className={`tc-sort${sort === key ? " is-on" : ""}`} onClick={() => setSort(key)}>
        {label}
        {sort === key ? " ▾" : ""}
      </button>
    </th>
  );

  return (
    <>
      <div className="card card-pad tc-toolbar">
        <input
          className="input tc-search"
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t("🔍 Tìm học sinh ở mọi lớp (gõ tên, có dấu hay không đều được)…")}
          aria-label={t("Tìm học sinh")}
        />
        <select className="input" value={grade} onChange={(e) => setGrade(e.target.value)} aria-label={t("Khối")}>
          <option value="">{t("Mọi khối")}</option>
          {[1, 2, 3, 4, 5].map((g) => (
            <option key={g} value={g}>
              {t("Khối {n}", { n: g })}
            </option>
          ))}
        </select>
        <select className="input" value={year} onChange={(e) => setYear(e.target.value)} aria-label={t("Năm học")}>
          <option value="">{t("Mọi năm học")}</option>
          {years.map((y) => (
            <option key={y} value={y}>
              {y}
            </option>
          ))}
        </select>
        <button type="button" className="btn btn--primary" onClick={() => setCreating((v) => !v)}>
          {creating ? t("Đóng") : t("+ Tạo lớp")}
        </button>
      </div>

      {creating && <CreateClass teachers={teachers} run={run} onDone={() => setCreating(false)} />}

      {query.trim() ? (
        <SearchResults
          query={query}
          grade={grade}
          classes={classes}
          run={run}
          cardActions={cardActions}
          onOpen={openPupil}
        />
      ) : (
        <div className="card card-pad">
          <h2 className="card-title">
            {t("Danh sách lớp")} ({shown.length})
          </h2>
          {!shown.length ? (
            <p className="tc-muted">{classes.length ? t("Không có lớp nào khớp bộ lọc.") : t("Chưa có lớp nào.")}</p>
          ) : (
            <div className="tc-scroll">
              <table className="coin-table tc-table tc-classes">
                <thead>
                  <tr>
                    {sortHead("name", t("Lớp"))}
                    {sortHead("year", t("Năm học"))}
                    {sortHead("teacher", t("GVCN"))}
                    {sortHead("size", t("Sĩ số"))}
                    <th>{t("Mã lớp")}</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {shown.map((c) => {
                    const open = openId === c.id;
                    const waiting = (cards[c.id] || []).length;
                    return (
                      <Fragment key={c.id}>
                        <tr className={open ? "is-open" : ""}>
                          <td>
                            <b>{c.name}</b> <span className="tc-muted">· {t("Khối {n}", { n: c.grade })}</span>
                            {waiting > 0 && (
                              <span className="badge badge--warn tc-badge" title={t("Thẻ đăng nhập chờ in")}>
                                🪪 {waiting}
                              </span>
                            )}
                          </td>
                          <td>{c.school_year || "–"}</td>
                          <td>{c.teacher ? c.teacher.full_name : <span className="tc-muted">{t("chưa có")}</span>}</td>
                          <td className="tc-num">
                            {c.student_count}/{c.max_students}
                          </td>
                          <td>
                            <b className="tc-code">{c.join_code}</b>
                          </td>
                          <td className="tc-actions-cell">
                            <div className="tc-row-actions">
                              <button
                                type="button"
                                className="btn btn--sm"
                                aria-expanded={open}
                                onClick={() => {
                                  setOpenId(open ? null : c.id);
                                  setFocus(null);
                                }}
                              >
                                {open ? t("Thu gọn") : t("Quản lý")}
                              </button>
                            </div>
                          </td>
                        </tr>
                        {open && (
                          <tr className="tc-class-panel-row">
                            <td colSpan={6}>
                              <ClassPanel
                                cls={c}
                                teachers={teachers}
                                classes={classes}
                                run={run}
                                cards={cards[c.id] || []}
                                cardActions={cardActions}
                                focus={focus}
                              />
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </>
  );
}

function CreateClass({ teachers, run, onDone }) {
  const t = useT();
  const [form, setForm] = useState({ name: "", grade: "1", school_year: "", teacher_id: "" });
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const free = teachers.filter((tc) => !tc.class_id);

  const create = async (e) => {
    e.preventDefault();
    const res = await run(
      () => schoolAdmin.createClass({ ...form, grade: Number(form.grade), teacher_id: form.teacher_id || null }),
      t("Đã tạo lớp {name}.", { name: form.name }),
    );
    if (res) onDone();
  };

  return (
    <form className="card card-pad" onSubmit={create}>
      <h2 className="card-title">{t("Tạo lớp")}</h2>
      <div className="form-grid">
        <label className="field">
          <span className="label">{t("Tên lớp")}</span>
          <input className="input" value={form.name} onChange={set("name")} required maxLength={60} placeholder="1A" />
        </label>
        <label className="field">
          <span className="label">{t("Khối")}</span>
          <select className="input" value={form.grade} onChange={set("grade")}>
            {[1, 2, 3, 4, 5].map((g) => (
              <option key={g} value={g}>
                {t("Lớp {n}", { n: g })}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="label">{t("Năm học")}</span>
          <input
            className="input"
            value={form.school_year}
            onChange={set("school_year")}
            maxLength={16}
            placeholder="2026-2027"
          />
        </label>
        <label className="field">
          <span className="label">{t("Giáo viên chủ nhiệm")}</span>
          <select className="input" value={form.teacher_id} onChange={set("teacher_id")}>
            <option value="">{t("— Chưa phân công —")}</option>
            {free.map((tc) => (
              <option key={tc.id} value={tc.id}>
                {tc.full_name}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="actions">
        <button type="submit" className="btn btn--primary">
          {t("Tạo lớp")}
        </button>
      </div>
    </form>
  );
}

// Pupils of every class matching the search box (the server ignores case and accents).
function SearchResults({ query, grade, classes, run, cardActions, onOpen }) {
  const t = useT();
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let live = true;
    const timer = window.setTimeout(() => {
      schoolAdmin
        .searchStudents({ q: query.trim(), ...(grade ? { grade } : {}) })
        .then((r) => live && (setResult(r.data), setError(null)))
        .catch((err) => live && setError(getErrorMessage(err, t("Không tìm được."))));
    }, 250);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [query, grade, tick, t]);

  if (error) return <p className="note note--err">{error}</p>;
  if (!result) return <p className="tc-muted">{t("Đang tìm…")}</p>;
  return (
    <div className="card card-pad">
      <h2 className="card-title">
        {t("Kết quả tìm “{q}”", { q: query.trim() })}{" "}
        <span className="tc-muted">
          (
          {result.total > result.students.length
            ? t("{n} em, hiện {shown} em đầu: gõ thêm để thu hẹp", { n: result.total, shown: result.students.length })
            : t("{n} em", { n: result.total })}
          )
        </span>
      </h2>
      {!result.students.length ? (
        <p className="tc-muted">{t("Không có học sinh nào khớp.")}</p>
      ) : (
        <div className="tc-scroll">
          <table className="coin-table tc-table">
            <thead>
              <tr>
                <th>{t("Học sinh")}</th>
                <th>{t("Lớp")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {result.students.map((s) => (
                <tr key={s.id}>
                  <td>
                    {s.avatar} {s.name}{" "}
                    {s.locked && <span className="badge badge--warn">{t("Tạm khóa (sai PIN)")}</span>}
                    {s.parent_linked && <span className="badge badge--ok">{t("Đã liên kết phụ huynh")}</span>}
                  </td>
                  <td>
                    <button type="button" className="tc-link" onClick={() => onOpen(s.class.id, s.id)}>
                      {s.class.name}
                    </button>{" "}
                    <span className="tc-muted">
                      · {t("Khối {n}", { n: s.class.grade })}
                      {s.class.school_year ? ` · ${s.class.school_year}` : ""}
                    </span>
                  </td>
                  <td className="tc-actions-cell">
                    <div className="tc-row-actions">
                      <PupilActions
                        pupil={s}
                        classId={s.class.id}
                        classes={classes}
                        run={run}
                        cardActions={cardActions}
                        onChanged={() => setTick((n) => n + 1)}
                      />
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// "Cấp PIN mới · Chuyển lớp · Xóa" on one line.
function PupilActions({ pupil, classId, classes, run, cardActions, onChanged }) {
  const t = useT();
  return (
    <>
      <button
        type="button"
        className="btn btn--sm"
        onClick={async () => {
          const pin = randomPin();
          const res = await run(
            () => schoolAdmin.updateStudent(pupil.id, { pin }),
            t("PIN mới của {name}: {pin}", { name: pupil.name, pin }),
          );
          if (res) cardActions.add(classId, { studentId: pupil.id, name: pupil.name, avatar: pupil.avatar, pin });
        }}
      >
        {t("Cấp PIN mới")}
      </button>
      <select
        className="input input--sm tc-move"
        value=""
        onChange={async (e) => {
          const to = e.target.value;
          if (!to) return;
          const res = await run(
            () => schoolAdmin.updateStudent(pupil.id, { class_id: to }),
            t("Đã chuyển {name}.", { name: pupil.name }),
          );
          if (res) cardActions.move(pupil.id, to);
          onChanged();
        }}
        aria-label={t("Chuyển lớp")}
      >
        <option value="">{t("Chuyển lớp…")}</option>
        {classes
          .filter((c) => c.id !== classId)
          .map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
              {c.school_year ? ` (${c.school_year})` : ""}
            </option>
          ))}
      </select>
      {pupil.parent_linked && (
        <button
          type="button"
          className="btn btn--sm"
          onClick={async () => {
            if (!window.confirm(t("Gỡ liên kết phụ huynh của {name}? Phụ huynh đúng có thể liên kết lại bằng mã lớp và mã PIN.", { name: pupil.name })))
              return;
            await run(() => schoolAdmin.unlinkParent(pupil.id), t("Đã gỡ liên kết phụ huynh của {name}.", { name: pupil.name }));
            onChanged();
          }}
        >
          {t("Gỡ phụ huynh")}
        </button>
      )}
      <button
        type="button"
        className="btn btn--sm btn--danger"
        onClick={async () => {
          if (!window.confirm(t("Xóa tài khoản của {name}? Kết quả làm bài của em cũng bị xóa.", { name: pupil.name })))
            return;
          const res = await run(() => schoolAdmin.deleteStudent(pupil.id), t("Đã xóa học sinh."));
          if (res) cardActions.drop(pupil.id);
          onChanged();
        }}
      >
        {t("Xóa")}
      </button>
    </>
  );
}

function ClassPanel({ cls, teachers, classes, run, cards, cardActions, focus }) {
  const t = useT();
  const [detail, setDetail] = useState(null);
  const [pupil, setPupil] = useState({ name: "", avatar: AVATARS[0], pin: randomPin() });
  const [filter, setFilter] = useState("");
  const [printing, setPrinting] = useState(false);
  const focusRef = useRef(null);

  const load = useCallback(() => {
    schoolAdmin
      .getClass(cls.id)
      .then((r) => setDetail(r.data))
      .catch(() => setDetail(null));
  }, [cls.id]);

  useEffect(() => {
    load();
  }, [load, cls.student_count]);

  useEffect(() => {
    if (focus && detail) focusRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [focus, detail]);

  const print = () => {
    setPrinting(true);
    // Let the "is-printing" mark reach the page before the print dialog opens; drop it afterwards.
    window.setTimeout(() => {
      window.print();
      setPrinting(false);
    }, 50);
  };

  const choices = teachers.filter((tc) => !tc.class_id || tc.class_id === cls.id);
  const students = detail?.students || [];
  const shown = filter.trim() ? students.filter((s) => fold(s.name).includes(fold(filter.trim()))) : students;

  const addPupil = async (e) => {
    e.preventDefault();
    const res = await run(() => schoolAdmin.createStudent(cls.id, pupil), t("Đã thêm {name}.", { name: pupil.name }));
    if (res) {
      cardActions.add(cls.id, { studentId: res.data?.id, name: pupil.name, avatar: pupil.avatar, pin: pupil.pin });
      setPupil({ name: "", avatar: AVATARS[(AVATARS.indexOf(pupil.avatar) + 1) % AVATARS.length], pin: randomPin() });
      load();
    }
  };

  return (
    <div className="tc-class-panel">
      <div className="tc-inline">
        <label className="field">
          <span className="label">{t("Giáo viên chủ nhiệm")}</span>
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
                t("Đã cập nhật giáo viên chủ nhiệm."),
              )
            }
          >
            <option value="">{t("— Chưa phân công —")}</option>
            {choices.map((tc) => (
              <option key={tc.id} value={tc.id}>
                {tc.full_name}
              </option>
            ))}
          </select>
        </label>
        <button
          type="button"
          className="btn"
          onClick={() =>
            window.confirm(t("Tạo mã lớp mới? Các máy đang nhớ mã cũ sẽ phải nhập lại.")) &&
            run(() => schoolAdmin.newClassCode(cls.id), t("Đã đổi mã lớp."))
          }
        >
          {t("Đổi mã lớp")}
        </button>
        <button
          type="button"
          className="btn btn--danger"
          onClick={() =>
            window.confirm(t("Xóa lớp {name}? Các đề của lớp cũng bị xóa.", { name: cls.name })) &&
            run(() => schoolAdmin.deleteClass(cls.id), t("Đã xóa lớp."))
          }
        >
          {t("Xóa lớp")}
        </button>
      </div>

      <form className="tc-inline" onSubmit={addPupil}>
        <label className="field">
          <span className="label">{t("Họ tên học sinh")}</span>
          <input
            className="input"
            value={pupil.name}
            onChange={(e) => setPupil({ ...pupil, name: e.target.value })}
            required
            maxLength={60}
          />
        </label>
        <label className="field">
          <span className="label">{t("Hình đại diện")}</span>
          <select
            className="input"
            value={pupil.avatar}
            onChange={(e) => setPupil({ ...pupil, avatar: e.target.value })}
          >
            {AVATARS.map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="label">{t("Mã PIN (4 số)")}</span>
          <input
            className="input input--num"
            value={pupil.pin}
            onChange={(e) => setPupil({ ...pupil, pin: e.target.value.replace(/\D/g, "").slice(0, 4) })}
            required
            pattern="\d{4}"
          />
        </label>
        <button type="submit" className="btn btn--primary" disabled={cls.student_count >= cls.max_students}>
          {t("Thêm học sinh")}
        </button>
      </form>

      {cards.length > 0 && (
        <div className="tc-cards">
          <p className="tc-muted">
            {t("Thẻ đăng nhập (mã PIN chỉ xem được trên máy này cho tới khi bấm Xong):")}{" "}
            <button type="button" className="btn btn--sm" onClick={print}>
              🖨 {t("In thẻ")}
            </button>{" "}
            <button
              type="button"
              className="btn btn--sm"
              onClick={() =>
                window.confirm(t("Đã in xong? Sau khi ẩn sẽ không xem lại được các mã PIN này.")) &&
                cardActions.clear(cls.id)
              }
            >
              {t("Xong, ẩn thẻ")}
            </button>
          </p>
          <div className={`tc-card-grid${printing ? " is-printing" : ""}`}>
            {cards.map((c) => (
              <div key={c.studentId || `${c.name}-${c.pin}`} className="tc-login-card">
                <span className="tc-login-avatar">{c.avatar}</span>
                <b>{c.name}</b>
                <span>{t("Lớp {name} · Mã lớp {code}", { name: cls.name, code: cls.join_code })}</span>
                <span>
                  PIN: <b>{c.pin}</b>
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="tc-pupils-head">
        <b>
          {t("Học sinh")} ({students.length}/{cls.max_students})
        </b>
        {students.length > 10 && (
          <input
            className="input input--sm"
            type="search"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder={t("Lọc tên trong lớp…")}
            aria-label={t("Lọc tên trong lớp")}
          />
        )}
      </div>
      {!detail ? (
        <p className="tc-muted">{t("Đang tải…")}</p>
      ) : !students.length ? (
        <p className="tc-muted">{t("Lớp chưa có học sinh.")}</p>
      ) : (
        <table className="coin-table tc-table tc-pupils">
          <tbody>
            {shown.map((s, i) => (
              <tr key={s.id} ref={s.id === focus ? focusRef : null} className={s.id === focus ? "is-focus" : ""}>
                <td className="tc-num tc-muted">{i + 1}</td>
                <td>
                  {s.avatar} {s.name} {s.locked && <span className="badge badge--warn">{t("Tạm khóa (sai PIN)")}</span>}
                  {s.parent_linked && <span className="badge badge--ok">{t("Đã liên kết phụ huynh")}</span>}
                </td>
                <td className="tc-actions-cell">
                  <div className="tc-row-actions">
                    <PupilActions
                      pupil={s}
                      classId={cls.id}
                      classes={classes}
                      run={run}
                      cardActions={cardActions}
                      onChanged={load}
                    />
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

// --- semester ranking ------------------------------------------------------------------------------------------------
function Ranking({ classes }) {
  const t = useT();
  const years = useMemo(
    () => [...new Set(classes.map((c) => c.school_year).filter(Boolean))].sort().reverse(),
    [classes],
  );
  const [filters, setFilters] = useState({ school_year: "", semester: "1", grade: "1", subject: "", top: "3" });
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const set = (k) => (e) => setFilters((f) => ({ ...f, [k]: e.target.value }));

  useEffect(() => {
    if (!filters.school_year && years.length) setFilters((f) => ({ ...f, school_year: years[0] }));
  }, [years, filters.school_year]);

  useEffect(() => {
    const params = Object.fromEntries(Object.entries(filters).filter(([, v]) => v !== ""));
    setData(null);
    schoolAdmin
      .rankings(params)
      .then((r) => (setData(r.data), setError(null)))
      .catch((err) => setError(getErrorMessage(err, t("Không tải được bảng xếp hạng."))));
  }, [filters, t]);

  const list = (entries, withClass) =>
    !entries.length ? (
      <p className="tc-muted">{t("Chưa có em nào làm đề trong học kỳ này.")}</p>
    ) : (
      <ol className="tc-rank">
        {entries.map((e) => (
          <li key={e.id}>
            <span className="tc-rank-medal">{MEDALS[e.rank - 1] || `${e.rank}.`}</span>
            <span className="tc-rank-name">
              {e.avatar} {e.name}
              {withClass && <span className="tc-muted"> · {e.class_name}</span>}
            </span>
            <b className="tc-rank-score">{fmt(e.average)}</b>
            <span className="tc-muted tc-rank-taken">
              {t("{taken}/{assigned} đề", { taken: e.taken, assigned: e.assigned })}
            </span>
          </li>
        ))}
      </ol>
    );

  return (
    <>
      <div className="card card-pad tc-toolbar">
        <select className="input" value={filters.school_year} onChange={set("school_year")} aria-label={t("Năm học")}>
          <option value="">{t("Mọi năm học")}</option>
          {years.map((y) => (
            <option key={y} value={y}>
              {y}
            </option>
          ))}
        </select>
        <select className="input" value={filters.semester} onChange={set("semester")} aria-label={t("Học kỳ")}>
          <option value="1">{t("Học kỳ I")}</option>
          <option value="2">{t("Học kỳ II")}</option>
        </select>
        <select className="input" value={filters.grade} onChange={set("grade")} aria-label={t("Khối")}>
          <option value="">{t("Mọi khối")}</option>
          {[1, 2, 3, 4, 5].map((g) => (
            <option key={g} value={g}>
              {t("Khối {n}", { n: g })}
            </option>
          ))}
        </select>
        <select className="input" value={filters.subject} onChange={set("subject")} aria-label={t("Môn")}>
          <option value="">{t("Mọi môn")}</option>
          <option value="toan">{t("Toán")}</option>
          <option value="tieng_viet">{t("Tiếng Việt")}</option>
        </select>
        <select className="input" value={filters.top} onChange={set("top")} aria-label={t("Số em")}>
          {[3, 5, 10].map((n) => (
            <option key={n} value={n}>
              {t("Top {n}", { n })}
            </option>
          ))}
        </select>
      </div>
      {error && <p className="note note--err">{error}</p>}
      {!error && !data && <p className="tc-muted">{t("Đang tải…")}</p>}
      {data && (
        <>
          <div className="card card-pad">
            <h2 className="card-title">
              {filters.grade ? t("Toàn khối {n}", { n: filters.grade }) : t("Toàn trường")}{" "}
              <span className="tc-muted">· {t("{n} đề đã giao", { n: data.exams })}</span>
            </h2>
            {list(data.overall, true)}
          </div>
          <div className="tc-rank-grid">
            {data.classes.map((c) => (
              <div key={c.id} className="card card-pad">
                <h3 className="card-title">
                  {t("Lớp {name}", { name: c.name })}{" "}
                  <span className="tc-muted">
                    · {t("{n} đề", { n: c.assigned })} · {t("{n} em có điểm", { n: c.ranked })}
                  </span>
                </h3>
                {c.assigned ? (
                  list(c.top, false)
                ) : (
                  <p className="tc-muted">{t("Lớp chưa giao đề nào trong học kỳ này.")}</p>
                )}
              </div>
            ))}
          </div>
          <p className="tc-muted">
            {t(
              "Điểm xếp hạng: trung bình điểm lần làm đầu của các đề lớp đã giao trong học kỳ (Giữa và Cuối học kỳ). Em bằng điểm nhau thì đồng hạng.",
            )}
          </p>
        </>
      )}
    </>
  );
}
