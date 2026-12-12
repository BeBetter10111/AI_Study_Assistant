import { LEVEL_NAMES, LEVELS, fmt } from "./labels";

// Ma trận + bản đặc tả of a blueprint. Both come from the same rows on the server, so they always agree.
export default function BlueprintView({ blueprint }) {
  if (!blueprint) return null;
  const { matrix, spec, errors = [], notes = [] } = blueprint;
  return (
    <div className="tc-blueprint">
      {errors.length > 0 && (
        <div className="note note--err" role="alert">
          <b>Ma trận chưa hợp lệ:</b>
          <ul>
            {errors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        </div>
      )}
      {notes.length > 0 && (
        <div className="note">
          <b>Hệ thống đã điều chỉnh đề xuất của AI:</b>
          <ul>
            {notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </div>
      )}

      <h3 className="tc-h3">I. Ma trận đề</h3>
      <div className="tc-scroll">
        <table className="tc-grid">
          <thead>
            <tr>
              <th rowSpan={2}>Chủ đề</th>
              <th rowSpan={2}>Nội dung</th>
              {LEVELS.map((lv) => (
                <th key={lv} colSpan={2}>
                  {LEVEL_NAMES[lv]}
                </th>
              ))}
              <th colSpan={3}>Tổng</th>
            </tr>
            <tr>
              {LEVELS.map((lv) => [
                <th key={`${lv}c`}>Số câu</th>,
                <th key={`${lv}p`}>Số điểm</th>,
              ])}
              <th>Số câu</th>
              <th>Số điểm</th>
              <th>Tỷ lệ %</th>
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
                    <td key={`${lv}c`} className="tc-num" title={c.questions.length ? `Câu ${c.questions.join(", ")}` : ""}>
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
              <th colSpan={2}>Tổng</th>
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
              <th colSpan={2}>Tỷ lệ %</th>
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

      <h3 className="tc-h3">II. Bản đặc tả đề</h3>
      <div className="tc-scroll">
        <table className="tc-grid">
          <thead>
            <tr>
              <th>Chủ đề</th>
              <th>Nội dung</th>
              <th>Yêu cầu cần đạt</th>
              <th>Mức độ</th>
              <th>Số câu</th>
              <th>Số điểm</th>
              <th>Tỷ lệ %</th>
              <th>Câu số</th>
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
