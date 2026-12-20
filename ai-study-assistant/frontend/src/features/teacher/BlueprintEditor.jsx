import { useEffect, useMemo, useState } from "react";
import { getErrorMessage, teacherApi } from "../../services/api";
import { LEVEL_NAMES } from "./labels";

import { useT } from "../../i18n/useT";
const parsePoints = (text) =>
  text
    .split(/[;\s]+/)
    .filter(Boolean)
    .map((p) => Number(p.replace(",", ".")));

// The teacher's own matrix: one row per (yêu cầu cần đạt, mức). Only outcomes of the programme scope can be picked;
// points are computed by the server unless the teacher types them (e.g. "1; 1; 1,5").
export default function BlueprintEditor({ exam, onSaved, onCancel }) {
  const t = useT();
  const [scope, setScope] = useState(null);
  const [rows, setRows] = useState(() =>
    (exam.blueprint?.rows || []).map((r) => ({
      outcome: r.outcome,
      level: r.level,
      count: r.count,
      points: "",
    })),
  );
  const [manualPoints, setManualPoints] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    teacherApi
      .curriculum(exam.subject, exam.term)
      .then((r) => setScope(r.data))
      .catch((err) => setError(getErrorMessage(err, t("Không tải được phạm vi chương trình."))));
  }, [exam.subject, exam.term, t]);

  const outcomes = useMemo(() => Object.fromEntries((scope?.outcomes || []).map((o) => [o.id, o])), [scope]);
  const topics = useMemo(() => {
    const map = new Map();
    for (const o of scope?.outcomes || []) {
      if (!map.has(o.topic)) map.set(o.topic, []);
      map.get(o.topic).push(o);
    }
    return [...map.entries()];
  }, [scope]);

  const total = rows.reduce((n, r) => n + (Number(r.count) || 0), 0);
  const setRow = (i, patch) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const addRow = () => {
    const first = scope?.outcomes?.[0];
    if (first) setRows((rs) => [...rs, { outcome: first.id, level: first.levels[0], count: 1, points: "" }]);
  };

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const payload = rows.map((r) => ({
        outcome: r.outcome,
        level: r.level,
        count: Number(r.count) || 1,
        item_points: manualPoints ? parsePoints(r.points) : null,
      }));
      const res = await teacherApi.saveBlueprint(exam.id, payload);
      onSaved(res.data);
    } catch (err) {
      setError(getErrorMessage(err, t("Không lưu được ma trận.")));
    } finally {
      setBusy(false);
    }
  };

  if (!scope) return error ? <p className="note note--err">{error}</p> : <p className="tc-muted">{t("Đang tải phạm vi chương trình…")}</p>;

  return (
    <div className="tc-editor">
      {scope.note && <p className="note">{scope.note}</p>}
      <p className="tc-muted">
        {t("Chỉ chọn được yêu cầu cần đạt thuộc phạm vi đã học đến thời điểm kiểm tra. Đề cần đủ ba mức độ và tổng điểm đúng bằng 10.")}
      </p>
      <table className="tc-grid tc-edit-grid">
        <thead>
          <tr>
            <th>{t("Yêu cầu cần đạt")}</th>
            <th>{t("Mức độ")}</th>
            <th>{t("Số câu")}</th>
            {manualPoints && <th>{t("Điểm từng câu")}</th>}
            <th />
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const o = outcomes[r.outcome];
            return (
              <tr key={i}>
                <td>
                  <select
                    className="input"
                    value={r.outcome}
                    onChange={(e) => {
                      const next = outcomes[e.target.value];
                      setRow(i, { outcome: e.target.value, level: next.levels.includes(r.level) ? r.level : next.levels[0] });
                    }}
                  >
                    {!o && <option value={r.outcome}>{r.outcome} (ngoài phạm vi)</option>}
                    {topics.map(([topic, list]) => (
                      <optgroup key={topic} label={topic}>
                        {list.map((x) => (
                          <option key={x.id} value={x.id}>
                            {x.id} – {x.text}
                          </option>
                        ))}
                      </optgroup>
                    ))}
                  </select>
                </td>
                <td>
                  <select className="input" value={r.level} onChange={(e) => setRow(i, { level: e.target.value })}>
                    {(o?.levels || ["M1", "M2", "M3"]).map((lv) => (
                      <option key={lv} value={lv}>
                        {t(LEVEL_NAMES[lv])}
                      </option>
                    ))}
                  </select>
                </td>
                <td>
                  <input
                    className="input input--num"
                    type="number"
                    min={1}
                    max={30}
                    value={r.count}
                    onChange={(e) => setRow(i, { count: e.target.value })}
                  />
                </td>
                {manualPoints && (
                  <td>
                    <input
                      className="input"
                      value={r.points}
                      placeholder={t("VD: 1; 1; 1,5")}
                      onChange={(e) => setRow(i, { points: e.target.value })}
                    />
                  </td>
                )}
                <td>
                  <button type="button" className="btn btn--danger" onClick={() => setRows((rs) => rs.filter((_, j) => j !== i))}>
                    ✕
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <div className="actions tc-actions-left">
        <button type="button" className="btn" onClick={addRow}>
          {t("+ Thêm dòng")}
        </button>
        <label className="tc-check">
          <input type="checkbox" checked={manualPoints} onChange={(e) => setManualPoints(e.target.checked)} /> {t("Tự nhập điểm từng câu (bội của 0,25)")}
        </label>
        <span className="tc-muted">{t("Tổng: {n} câu", { n: total })}</span>
      </div>
      {error && <p className="note note--err">{error}</p>}
      <div className="actions">
        {onCancel && (
          <button type="button" className="btn" onClick={onCancel}>
            {t("Hủy")}
          </button>
        )}
        <button type="button" className="btn btn--primary" onClick={save} disabled={busy || !rows.length}>
          {busy ? t("Đang lưu…") : t("Lưu ma trận")}
        </button>
      </div>
    </div>
  );
}
