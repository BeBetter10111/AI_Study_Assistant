import { useCallback, useEffect, useRef, useState } from "react";
import { getErrorMessage, teacherApi } from "../../services/api";
import FillLines from "../kids/FillLines";
import Figures from "../kids/KidFigure";
import { blanksIn } from "../kids/figures";
import { fmt } from "./labels";

import { msg } from "../../i18n/language";
import { useT } from "../../i18n/useT";
const LETTERS = "ABCD";
const STATUS = {
  reading: [msg("AI đang đọc ảnh…"), "warn"],
  review: [msg("Chờ thầy/cô xác nhận"), "warn"],
  graded: [msg("Đã chấm"), "ok"],
  returned: [msg("Đã yêu cầu chụp lại"), ""],
};
const WAITING = ["reading", "review"];

// Tests done on paper: who handed in photos, and the check of what was read before anything is graded.
export default function PhotoReview({ examId, students }) {
  const t = useT();
  const [papers, setPapers] = useState(null);
  const [openId, setOpenId] = useState(null);
  const [error, setError] = useState(null);
  const [student, setStudent] = useState("");
  const [busy, setBusy] = useState(false);
  const input = useRef(null);

  const load = useCallback(
    () =>
      teacherApi
        .listPapers(examId)
        .then((r) => setPapers(r.data))
        .catch((err) => setError(getErrorMessage(err, t("Không tải được bài làm trên giấy.")))),
    [examId, t],
  );
  const reading = (papers || []).some((p) => p.status === "reading");
  useEffect(() => {
    load();
    if (!reading) return undefined;
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  }, [load, reading]);

  const upload = async (e) => {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    if (!files.length) return;
    setBusy(true);
    setError(null);
    try {
      await teacherApi.uploadPaper(examId, student, files);
      setStudent("");
      await load();
    } catch (err) {
      setError(getErrorMessage(err, t("Không nộp được ảnh.")));
    } finally {
      setBusy(false);
    }
  };

  if (openId) {
    return (
      <PaperCheck
        examId={examId}
        paperId={openId}
        onBack={() => {
          setOpenId(null);
          load();
        }}
      />
    );
  }
  const waitingFor = new Set((papers || []).filter((p) => WAITING.includes(p.status)).map((p) => p.student_id));
  return (
    <div className="card card-pad">
      <h3 className="card-title">{t("Bài làm trên giấy")}</h3>
      <p className="tc-muted">
        {t("AI chỉ đọc câu trả lời trong ảnh. Điểm được ghi sau khi thầy/cô đối chiếu và xác nhận.")}
      </p>
      {error && <p className="note note--err">{error}</p>}
      <div className="tc-inline">
        <label className="field">
          <span className="label">{t("Nộp thay học sinh")}</span>
          <select className="input" value={student} onChange={(e) => setStudent(e.target.value)}>
            <option value="">{t("Chọn học sinh…")}</option>
            {students.map((s) => (
              <option key={s.id} value={s.id} disabled={waitingFor.has(s.id)}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
        <input ref={input} type="file" accept="image/jpeg,image/png,image/webp" multiple onChange={upload} hidden />
        <button type="button" className="btn" disabled={!student || busy} onClick={() => input.current?.click()}>
          {busy ? t("Đang nộp…") : t("📷 Chọn ảnh (tối đa 4)")}
        </button>
      </div>
      {papers && !papers.length && <p className="tc-muted">{t("Chưa có bài nào nộp bằng ảnh.")}</p>}
      {papers && papers.length > 0 && (
        <table className="coin-table tc-table">
          <thead>
            <tr>
              <th>{t("Học sinh")}</th>
              <th>{t("Trạng thái")}</th>
              <th>{t("Câu cần xem kỹ")}</th>
              <th>{t("Điểm")}</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {papers.map((p) => {
              const [label, tone] = STATUS[p.status] || [p.status, ""];
              return (
                <tr key={p.id}>
                  <td>
                    {p.avatar} {p.name}
                  </td>
                  <td>
                    <span className={`badge${tone ? ` badge--${tone}` : ""}`}>{t(label)}</span>
                  </td>
                  <td>{p.status === "review" ? p.unclear : ""}</td>
                  <td>{p.score === null ? "" : fmt(p.score)}</td>
                  <td>
                    {WAITING.includes(p.status) && (
                      <button type="button" className="btn" onClick={() => setOpenId(p.id)}>
                        {p.status === "reading" ? t("Tự nhập, không chờ AI") : t("Đối chiếu")}
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </div>
  );
}

// "Điền nhiều ô": one text per blank, "" = still to be entered, null = the pupil left this blank empty.
const emptyAnswer = (item) => {
  if (item.type === "dung_sai") return item.statements.map(() => null);
  if (item.type === "dien_nhieu") return Array(blanksIn(item.statements)).fill("");
  return item.type === "dien_so" ? "" : null;
};
const fromRead = (item, read) => (item.type === "dien_so" ? String(read) : item.type === "dien_nhieu" ? read.map(String) : read);
const complete = (item, v) =>
  item.type === "dien_nhieu" ? v.every((x) => x === null || /^\d{1,6}$/.test(x)) : item.type === "dung_sai" ? v.every((x) => x !== null) : item.type === "dien_so" ? /^\d{1,6}$/.test(v) : v !== null;

function PaperCheck({ examId, paperId, onBack }) {
  const t = useT();
  const [paper, setPaper] = useState(null);
  const [photos, setPhotos] = useState([]);
  const [answers, setAnswers] = useState({}); // no → value in the form of the field
  const [blank, setBlank] = useState({}); // no → the pupil left it blank
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    const urls = [];
    (async () => {
      try {
        const { data } = await teacherApi.getPaper(examId, paperId);
        if (!alive) return;
        const start = {};
        data.items.forEach((it) => {
          const read = data.read[it.no]?.value ?? null;
          start[it.no] = read === null ? emptyAnswer(it) : fromRead(it, read);
        });
        setAnswers(start);
        setPaper(data);
        for (let n = 1; n <= data.photos; n += 1) {
          const res = await teacherApi.paperPhoto(examId, paperId, n);
          if (!alive) return;
          urls.push(URL.createObjectURL(res.data));
          setPhotos([...urls]);
        }
      } catch (err) {
        if (alive) setError(getErrorMessage(err, t("Không tải được bài làm.")));
      }
    })();
    return () => {
      alive = false;
      urls.forEach((u) => URL.revokeObjectURL(u));
    };
  }, [examId, paperId, t]);

  const act = async (fn) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      onBack();
    } catch (err) {
      setError(getErrorMessage(err, t("Không thực hiện được.")));
      setBusy(false);
    }
  };

  const back = (
    <button type="button" className="btn" onClick={onBack} disabled={busy}>
      {t("⬅ Danh sách bài làm")}
    </button>
  );
  if (!paper) {
    return (
      <div className="card card-pad">
        {back}
        {error ? <p className="note note--err">{error}</p> : <p className="tc-muted">{t("Đang tải…")}</p>}
      </div>
    );
  }
  const left = paper.items.filter((it) => !blank[it.no] && !complete(it, answers[it.no])).length;
  const confirm = () =>
    act(() =>
      teacherApi.confirmPaper(
        examId,
        paperId,
        Object.fromEntries(paper.items.map((it) => [it.no, blank[it.no] ? null : answers[it.no]])),
      ),
    );

  return (
    <div className="card card-pad">
      <div className="tc-ws-head">
        {back}
        <h3 className="card-title">
          {paper.avatar} {paper.name}
        </h3>
      </div>
      {paper.job_error && <p className="note">{paper.job_error}</p>}
      {error && <p className="note note--err">{error}</p>}
      <div className="tc-review">
        <div className="tc-review-photos">
          {photos.map((url, i) => (
            <a key={url} href={url} target="_blank" rel="noreferrer" title={t("Mở ảnh lớn")}>
              <img src={url} alt={t("Ảnh bài làm {n}", { n: i + 1 })} />
            </a>
          ))}
        </div>
        <div>
          {paper.items.map((it) => {
            const value = answers[it.no];
            const isBlank = Boolean(blank[it.no]);
            const set = (v) => setAnswers({ ...answers, [it.no]: v });
            return (
              <div key={it.no} className={`tc-review-item${!isBlank && !complete(it, value) ? " is-unclear" : ""}`}>
                <div>
                  <b>{t("Câu {n}.", { n: it.no })}</b> <Figures text={it.question} />
                </div>
                <div className="tc-review-answer">
                  {it.type === "mcq" &&
                    it.options.map((o, i) => (
                      <button key={i} type="button" className="btn" aria-pressed={!isBlank && value === i} disabled={isBlank} onClick={() => set(i)}>
                        {LETTERS[i]}
                      </button>
                    ))}
                  {it.type === "dien_so" && (
                    <input
                      className="input input--num"
                      inputMode="numeric"
                      maxLength={6}
                      value={isBlank ? "" : value}
                      disabled={isBlank}
                      aria-label={t("Câu {n}.", { n: it.no })}
                      onChange={(e) => set(e.target.value.replace(/\D/g, ""))}
                    />
                  )}
                  {it.type === "dien_nhieu" && (
                    <FillLines
                      lines={it.statements}
                      blank={(n) => {
                        const put = (text) => set(value.map((v, k) => (k === n ? text : v)));
                        return (
                          <span className="tc-review-blank">
                            <input
                              className="input input--num"
                              inputMode="numeric"
                              maxLength={6}
                              value={isBlank ? "" : (value[n] ?? "")}
                              disabled={isBlank || value[n] === null}
                              aria-label={t("Câu {n}, ô {k}", { n: it.no, k: n + 1 })}
                              onChange={(e) => put(e.target.value.replace(/\D/g, ""))}
                            />
                            <button
                              type="button"
                              className="btn"
                              aria-pressed={!isBlank && value[n] === null}
                              disabled={isBlank}
                              title={t("Học sinh bỏ trống ô này")}
                              aria-label={t("Học sinh bỏ trống ô này")}
                              onClick={() => put(value[n] === null ? "" : null)}
                            >
                              ∅
                            </button>
                          </span>
                        );
                      }}
                    />
                  )}
                  {it.type === "dung_sai" &&
                    it.statements.map((s, i) => (
                      <span key={i} className="tc-review-tf">
                        {String.fromCharCode(97 + i)}){" "}
                        {[true, false].map((mark) => (
                          <button
                            key={String(mark)}
                            type="button"
                            className="btn"
                            aria-pressed={!isBlank && value[i] === mark}
                            disabled={isBlank}
                            onClick={() => set(value.map((v, k) => (k === i ? mark : v)))}
                          >
                            {mark ? "Đ" : "S"}
                          </button>
                        ))}
                      </span>
                    ))}
                  <label className="tc-check">
                    <input type="checkbox" checked={isBlank} onChange={(e) => setBlank({ ...blank, [it.no]: e.target.checked })} />
                    {t("Bỏ trống")}
                  </label>
                </div>
              </div>
            );
          })}
        </div>
      </div>
      <div className="actions">
        {left > 0 && <span className="tc-muted">{t("Còn {n} câu cần nhập hoặc đánh dấu bỏ trống.", { n: left })}</span>}
        <button
          type="button"
          className="btn"
          disabled={busy}
          onClick={() => window.confirm(t("Trả lại và yêu cầu học sinh chụp lại bài này?")) && act(() => teacherApi.returnPaper(examId, paperId))}
        >
          {t("Yêu cầu chụp lại")}
        </button>
        <button type="button" className="btn btn--primary" disabled={busy || left > 0} onClick={confirm}>
          {t("✓ Xác nhận và chấm điểm")}
        </button>
      </div>
    </div>
  );
}
