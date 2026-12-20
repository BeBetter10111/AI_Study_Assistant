import { useState } from "react";
import { getErrorMessage, teacherApi } from "../../services/api";
import Figures from "../kids/KidFigure";
import { LEVEL_NAMES, TYPE_NAMES, fmt } from "./labels";

import { msg } from "../../i18n/language";
import { useT } from "../../i18n/useT";
const LETTERS = "ABCD";
const SOURCES = {
  template: [msg("Mẫu chuẩn"), msg("Câu do hệ thống tạo theo mẫu: đáp án và hình vẽ được tính sẵn, luôn đúng.")],
  ai: [msg("AI viết"), msg("Câu do AI viết; hệ thống đã kiểm tra lại đáp án và đối chiếu với ma trận.")],
  teacher: [msg("Thầy/cô sửa"), msg("Câu đã được thầy/cô sửa.")],
};

// The pictures of a text ([[shape:…]], [[clock:…]]) as pupils will see them, under the field that holds the code.
function Preview({ text }) {
  const t = useT();
  if (!text || !text.includes("[[")) return null;
  return (
    <div className="tc-figure" aria-label={t("Hình học sinh sẽ thấy")}>
      <Figures text={text} />
    </div>
  );
}

// One editable item per blueprint slot: the slot fixes the outcome, the level and the points; the teacher (or the AI)
// writes the question and the key. The server writes the marking guide and runs the đối chiếu again on save.
const blank = (slot) => ({
  no: slot.no,
  type: slot.type,
  question: "",
  options: ["", "", "", ""],
  statements: Array.from({ length: slot.statements || 2 }, () => ""),
  answer: slot.type === "dung_sai" ? Array.from({ length: slot.statements || 2 }, () => true) : slot.type === "mcq" ? 0 : "",
  explanation: "",
});

const fromItem = (it, slot) => ({
  ...blank(slot),
  ...it,
  options: it.type === "mcq" ? [...(it.options || []), "", "", "", ""].slice(0, 4) : ["", "", "", ""],
  statements: it.type === "dung_sai" ? [...(it.statements || [])] : blank(slot).statements,
  answer: it.answer ?? blank(slot).answer,
});

const toPayload = (d) => {
  const base = { no: d.no, type: d.type, question: d.question, explanation: d.explanation };
  if (d.type === "mcq") {
    const options = d.options.map((o) => o.trim()).filter(Boolean);
    return { ...base, options, answer: Number(d.answer) };
  }
  if (d.type === "dung_sai") return { ...base, statements: d.statements, answer: d.answer };
  return { ...base, answer: d.answer === "" ? null : Number(d.answer) };
};

export default function PaperEditor({ exam, readOnly, onSaved }) {
  const t = useT();
  const slots = exam.slots || [];
  const items = Object.fromEntries((exam.items || []).map((it) => [it.no, it]));
  const checks = Object.fromEntries((exam.check?.items || []).map((c) => [c.no, c]));
  const [drafts, setDrafts] = useState(() =>
    Object.fromEntries(slots.map((s) => [s.no, items[s.no] ? fromItem(items[s.no], s) : blank(s)])),
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [dirty, setDirty] = useState(false);

  const update = (no, patch) => {
    setDrafts((d) => ({ ...d, [no]: { ...d[no], ...patch } }));
    setDirty(true);
  };

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await teacherApi.savePaper(exam.id, slots.map((s) => toPayload(drafts[s.no])));
      setDirty(false);
      onSaved(res.data);
    } catch (err) {
      setError(getErrorMessage(err, t("Không lưu được đề.")));
    } finally {
      setBusy(false);
    }
  };

  const check = exam.check;
  return (
    <div className="tc-paper">
      {check && (
        <div className={`note ${check.ok ? "note--ok" : "note--err"}`}>
          {check.ok
            ? t("Đối chiếu xong: cả {n} câu khớp ma trận và bản đặc tả, tổng điểm 10.", { n: slots.length })
            : t("Đề còn câu chưa khớp ma trận/đặc tả (dấu ⚠). Sửa xong mới giao được cho lớp.")}
          {check.errors?.length > 0 && (
            <ul>
              {check.errors.map((e) => (
                <li key={e}>{e}</li>
              ))}
            </ul>
          )}
          {check.warnings > 0 && <div>{t("AI rà soát có")} {check.warnings} lưu ý (không chặn giao đề) — xem từng câu.</div>}
        </div>
      )}

      {exam.passage && (
        <div className="card card-pad tc-passage">
          <b>{t("Bài đọc:")} {exam.passage.title}</b>
          <p>{exam.passage.text}</p>
        </div>
      )}

      {slots.map((slot) => {
        const d = drafts[slot.no];
        const c = checks[slot.no];
        const issues = c?.issues || [];
        const warnings = c?.warnings || [];
        return (
          <div key={slot.no} className={`card card-pad tc-item${issues.length ? " has-issues" : ""}`}>
            <div className="tc-item-head">
              <b>{t("Câu")} {slot.no}</b>
              <span className="badge">{t(LEVEL_NAMES[slot.level])}</span>
              <span className="badge">{t("{n} điểm", { n: fmt(slot.points) })}</span>
              <span className="tc-muted" title={slot.requirement}>
                {slot.outcome} – {slot.requirement}
              </span>
              {SOURCES[items[slot.no]?.source] && (
                <span className="badge" title={t(SOURCES[items[slot.no].source][1])}>
                  {t(SOURCES[items[slot.no].source][0])}
                </span>
              )}
              {c && (issues.length ? <span className="badge badge--err">{t("⚠ Chưa đạt")}</span> : <span className="badge badge--ok">{t("✓ Khớp")}</span>)}
            </div>
            {issues.length > 0 && (
              <ul className="tc-issues">
                {issues.map((i) => (
                  <li key={i}>⚠ {i}</li>
                ))}
              </ul>
            )}
            {warnings.length > 0 && (
              <ul className="tc-warnings">
                {warnings.map((w) => (
                  <li key={w}>ℹ {w}</li>
                ))}
              </ul>
            )}

            <div className="tc-item-row">
              <label className="field">
                <span className="label">{t("Dạng câu")}</span>
                <select
                  className="input"
                  value={d.type}
                  disabled={readOnly}
                  onChange={(e) => update(slot.no, { ...blank({ ...slot, type: e.target.value }), question: d.question, explanation: d.explanation })}
                >
                  {slot.types.map((tp) => (
                    <option key={tp} value={tp}>
                      {t(TYPE_NAMES[tp])}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field tc-grow">
                <span className="label">{t("Câu hỏi")}</span>
                <textarea className="input" rows={2} value={d.question} readOnly={readOnly} onChange={(e) => update(slot.no, { question: e.target.value })} />
                <Preview text={d.question} />
              </label>
            </div>

            {d.type === "mcq" && (
              <div className="tc-options">
                {d.options.map((o, i) => (
                  <label key={i} className="tc-option">
                    <input
                      type="radio"
                      name={`ans-${slot.no}`}
                      checked={Number(d.answer) === i}
                      disabled={readOnly}
                      onChange={() => update(slot.no, { answer: i })}
                      aria-label={t("Đáp án đúng là {letter}", { letter: LETTERS[i] })}
                    />
                    <b>{LETTERS[i]}.</b>
                    <input
                      className="input"
                      value={o}
                      readOnly={readOnly}
                      placeholder={i < 3 ? t("Phương án") : t("Phương án (không bắt buộc)")}
                      onChange={(e) => update(slot.no, { options: d.options.map((x, j) => (j === i ? e.target.value : x)) })}
                    />
                    <Preview text={o} />
                  </label>
                ))}
              </div>
            )}

            {d.type === "dung_sai" && (
              <div className="tc-options">
                {d.statements.map((s, i) => (
                  <div key={i} className="tc-option">
                    <b>{String.fromCharCode(97 + i)})</b>
                    <input
                      className="input"
                      value={s}
                      readOnly={readOnly}
                      onChange={(e) => update(slot.no, { statements: d.statements.map((x, j) => (j === i ? e.target.value : x)) })}
                    />
                    <div className="segmented">
                      {[
                        [true, t("Đ")],
                        [false, t("S")],
                      ].map(([v, label]) => (
                        <button
                          key={label}
                          type="button"
                          aria-pressed={d.answer?.[i] === v}
                          disabled={readOnly}
                          onClick={() => update(slot.no, { answer: d.answer.map((x, j) => (j === i ? v : x)) })}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
                {!readOnly && (
                  <p className="tc-muted">
                    {slot.statements
                      ? t("Với {points} điểm, câu Đúng/Sai cần đúng {n} ý (mỗi ý là bội của 0,25 điểm).", { points: fmt(slot.points), n: slot.statements })
                      : t("Số điểm của câu này không chia đều được cho các ý: nên chọn dạng khác.")}
                    {d.statements.length < 4 && (
                      <button
                        type="button"
                        className="btn tc-small"
                        onClick={() => update(slot.no, { statements: [...d.statements, ""], answer: [...d.answer, true] })}
                      >
                        {t("+ ý")}
                      </button>
                    )}
                    {d.statements.length > 2 && (
                      <button
                        type="button"
                        className="btn tc-small"
                        onClick={() => update(slot.no, { statements: d.statements.slice(0, -1), answer: d.answer.slice(0, -1) })}
                      >
                        {t("− ý")}
                      </button>
                    )}
                  </p>
                )}
              </div>
            )}

            {d.type === "dien_so" && (
              <label className="field tc-narrow">
                <span className="label">{t("Đáp án (số)")}</span>
                <input
                  className="input input--num"
                  inputMode="numeric"
                  value={d.answer ?? ""}
                  readOnly={readOnly}
                  onChange={(e) => update(slot.no, { answer: e.target.value.replace(/\D/g, "").slice(0, 4) })}
                />
              </label>
            )}

            <label className="field">
              <span className="label">{t("Giải thích ngắn")} {slot.level === "M3" ? t("(bắt buộc với câu Mức 3)") : t("(không bắt buộc)")}</span>
              <input className="input" value={d.explanation || ""} readOnly={readOnly} onChange={(e) => update(slot.no, { explanation: e.target.value })} />
            </label>
            {items[slot.no]?.guide && !dirty && (
              <p className="tc-guide">
                <b>{t("Hướng dẫn chấm:")}</b> {items[slot.no].guide}
              </p>
            )}
          </div>
        );
      })}

      {error && <p className="note note--err">{error}</p>}
      {!readOnly && (
        <div className="actions tc-sticky">
          {dirty && <span className="tc-muted">{t("Có thay đổi chưa lưu")}</span>}
          <button type="button" className="btn btn--primary" onClick={save} disabled={busy}>
            {busy ? t("Đang lưu và đối chiếu…") : t("Lưu và đối chiếu lại")}
          </button>
        </div>
      )}
    </div>
  );
}
