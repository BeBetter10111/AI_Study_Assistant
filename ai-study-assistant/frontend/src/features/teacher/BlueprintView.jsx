import { LEVEL_NAMES, LEVELS, fmt } from "./labels";

import { useT } from "../../i18n/useT";
// Ma trận + bản đặc tả of a blueprint. Both come from the same rows on the server, so they always agree.
export default function BlueprintView({ blueprint }) {
  const t = useT();
  if (!blueprint) return null;
  const { matrix, spec, errors = [], notes = [] } = blueprint;
  return (
    <div className="tc-blueprint">
      {errors.length > 0 && (
        <div className="note note--err" role="alert">
          <b>{t("Ma trận chưa hợp lệ:")}</b>
          <ul>
            {errors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        </div>
      )}
      {notes.length > 0 && (
        <div className="note">
          <b>{t("Hệ thống đã điều chỉnh đề xuất của AI:")}</b>
          <ul>
            {notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </div>
      )}

      <h3 className="tc-h3">{t("I. Ma trận đề")}</h3>
      <div className="tc-scroll">
        <table className="tc-grid">
          <thead>
            <tr>
              <th rowSpan={2}>{t("Chủ đề")}</th>
              <th rowSpan={2}>{t("Nội dung")}</th>
              {LEVELS.map((lv) => (
                <th key={lv} colSpan={2}>
                  {t(LEVEL_NAMES[lv])}
                </th>
              ))}
              <th colSpan={3}>{t("Tổng")}</th>
            </tr>
            <tr>
              {LEVELS.map((lv) => [
                <th key={`${lv}c`}>{t("Số câu")}</th>,
                <th key={`${lv}p`}>{t("Số điểm")}</th>,
              ])}
              <th>{t("Số câu")}</th>
              <th>{t("Số điểm")}</th>
              <th>{t("Tỷ lệ %")}</th>
            </tr>
          </thead>
          <tbody>
            {matrix.lines.map((line) => (
              <tr key={`${line.topic}-${line.content}`}>
                <td>{line.topic}</td>
                <td>{line.content}</td>
                {LEVELS.map((lv) => {
                  const c = line.cells[lv];
                  return [
                    <td key={`${lv}c`} className="tc-num" title={c.questions.length ? t("Câu {list}", { list: c.questions.join(", ") }) : ""}>
                      {c.count || ""}
                    </td>,
                    <td key={`${lv}p`} className="tc-num">
                      {c.count ? fmt(c.points) : ""}
                    </td>,
                  ];
                })}
                <td className="tc-num">{line.count}</td>
                <td className="tc-num">{fmt(line.points)}</td>
                <td className="tc-num">{fmt(line.percent)}%</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th colSpan={2}>{t("Tổng")}</th>
              {LEVELS.map((lv) => [
                <th key={`${lv}c`} className="tc-num">
                  {matrix.totals[lv].count}
                </th>,
                <th key={`${lv}p`} className="tc-num">
                  {fmt(matrix.totals[lv].points)}
                </th>,
              ])}
              <th className="tc-num">{matrix.total.count}</th>
              <th className="tc-num">{fmt(matrix.total.points)}</th>
              <th className="tc-num">{fmt(matrix.total.percent)}%</th>
            </tr>
            <tr>
              <th colSpan={2}>{t("Tỷ lệ %")}</th>
              {LEVELS.map((lv) => (
                <th key={lv} colSpan={2} className="tc-num">
                  {fmt(matrix.totals[lv].percent)}%
                </th>
              ))}
              <th colSpan={3} />
            </tr>
          </tfoot>
        </table>
      </div>

      <h3 className="tc-h3">{t("II. Bản đặc tả đề")}</h3>
      <div className="tc-scroll">
        <table className="tc-grid">
          <thead>
            <tr>
              <th>{t("Chủ đề")}</th>
              <th>{t("Nội dung")}</th>
              <th>{t("Yêu cầu cần đạt")}</th>
              <th>{t("Mức độ")}</th>
              <th>{t("Số câu")}</th>
              <th>{t("Số điểm")}</th>
              <th>{t("Tỷ lệ %")}</th>
              <th>{t("Câu số")}</th>
            </tr>
          </thead>
          <tbody>
            {spec.map((s) => (
              <tr key={s.row}>
                <td>{s.topic}</td>
                <td>{s.content}</td>
                <td>
                  <span className="tc-code-sm">{s.outcome}</span> {s.requirement}
                </td>
                <td>{s.level_name}</td>
                <td className="tc-num">{s.count}</td>
                <td className="tc-num">{fmt(s.points)}</td>
                <td className="tc-num">{fmt(s.percent)}%</td>
                <td>{s.questions.join(", ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
