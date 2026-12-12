import { useEffect, useState } from "react";
import { getErrorMessage, teacherApi } from "../../services/api";
import { LEVEL_NAMES, fmt } from "./labels";

function Bar({ value, max = 100, label }) {
  const pct = value === null || value === undefined ? 0 : Math.max(0, Math.min(100, (value / max) * 100));
  return (
    <div className="tc-bar" title={label}>
      <span style={{ width: `${pct}%` }} />
    </div>
  );
}

// Statistics of one test: summary, score bands, success by level / topic / question (first attempts), and pupils.
export function ExamStats({ examId }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    teacherApi
      .examStats(examId)
      .then((r) => setData(r.data))
      .catch((err) => setError(getErrorMessage(err, "Không tải được thống kê.")));
  }, [examId]);

  if (error) return <p className="note note--err">{error}</p>;
  if (!data) return <p className="tc-muted">Đang tải thống kê…</p>;
  const s = data.summary;
  const maxBand = Math.max(1, ...data.bands.map((b) => b.count));

  return (
    <div className="tc-stats">
      <div className="tc-kpis">
        <div className="tc-kpi">
          <span>Đã làm</span>
          <b>
            {s.done}/{s.class_size}
          </b>
        </div>
        <div className="tc-kpi">
          <span>Điểm TB (lần đầu)</span>
          <b>{fmt(s.average)}</b>
        </div>
        <div className="tc-kpi">
          <span>Điểm TB (cao nhất)</span>
          <b>{fmt(s.average_best)}</b>
        </div>
        <div className="tc-kpi">
          <span>Cao nhất / thấp nhất</span>
          <b>
            {fmt(s.highest)} / {fmt(s.lowest)}
          </b>
        </div>
      </div>

      <div className="tc-two">
        <div className="card card-pad">
          <h3 className="tc-h3">Phổ điểm (lần đầu)</h3>
          {data.bands.map((b) => (
            <div key={b.code} className="tc-bar-row">
              <span>{b.label}</span>
              <Bar value={b.count} max={maxBand} label={`${b.count} em`} />
              <b>{b.count} em</b>
            </div>
          ))}
        </div>
        <div className="card card-pad">
          <h3 className="tc-h3">Tỷ lệ đạt theo mức độ</h3>
          {data.levels.map((l) => (
            <div key={l.level} className="tc-bar-row">
              <span>{LEVEL_NAMES[l.level]}</span>
              <Bar value={l.success} />
              <b>{fmt(l.success)}%</b>
            </div>
          ))}
          <h3 className="tc-h3">Theo chủ đề</h3>
          {data.topics.map((t) => (
            <div key={t.topic} className="tc-bar-row">
              <span>{t.topic}</span>
              <Bar value={t.success} />
              <b>{fmt(t.success)}%</b>
            </div>
          ))}
        </div>
      </div>

      <div className="card card-pad">
        <h3 className="tc-h3">Từng câu (lần làm đầu tiên)</h3>
        <table className="tc-grid">
          <thead>
            <tr>
              <th>Câu</th>
              <th>Mức</th>
              <th>Nội dung</th>
              <th>Tỷ lệ làm đúng</th>
            </tr>
          </thead>
          <tbody>
            {data.questions.map((q) => (
              <tr key={q.no} className={q.success !== null && q.success < 50 ? "tc-weak" : ""}>
                <td className="tc-num">{q.no}</td>
                <td>{q.level}</td>
                <td>{q.question.replace(/\[\[[^\]]*\]\]/g, "🖼")}</td>
                <td>
                  <div className="tc-bar-row">
                    <Bar value={q.success} />
                    <b>{q.success === null ? "–" : `${fmt(q.success)}%`}</b>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="tc-muted">Câu tô màu: dưới 50% học sinh làm đúng — nên ôn lại nội dung này.</p>
      </div>

      <div className="card card-pad">
        <h3 className="tc-h3">Học sinh</h3>
        <table className="tc-grid">
          <thead>
            <tr>
              <th>Học sinh</th>
              <th>Lần đầu</th>
              <th>Cao nhất</th>
              <th>Số lần làm</th>
            </tr>
          </thead>
          <tbody>
            {data.pupils.map((p) => (
              <tr key={p.id}>
                <td>
                  {p.avatar} {p.name}
                </td>
                <td className="tc-num">{p.first === null ? <span className="tc-muted">Chưa làm</span> : fmt(p.first)}</td>
                <td className="tc-num">{fmt(p.best)}</td>
                <td className="tc-num">{p.attempts}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// Every pupil × every published test (first score, best in brackets) and each pupil's average.
export function ClassStats() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    teacherApi
      .classStats()
      .then((r) => setData(r.data))
      .catch((err) => setError(getErrorMessage(err, "Không tải được bảng điểm.")));
  }, []);

  if (error) return <p className="note note--err">{error}</p>;
  if (!data) return <p className="tc-muted">Đang tải bảng điểm…</p>;
  if (!data.exams.length) return <p className="tc-muted">Chưa có đề nào được giao cho lớp.</p>;
  return (
    <div className="card card-pad tc-scroll">
      <table className="tc-grid">
        <thead>
          <tr>
            <th>Học sinh</th>
            {data.exams.map((e) => (
              <th key={e.id}>{e.title}</th>
            ))}
            <th>TB lần đầu</th>
          </tr>
        </thead>
        <tbody>
          {data.rows.map((r) => (
            <tr key={r.id}>
              <td>
                {r.avatar} {r.name}
              </td>
              {r.cells.map((c) => (
                <td key={c.exam_id} className="tc-num">
                  {c.first === null ? "–" : fmt(c.first)}
                  {c.best !== null && c.best !== c.first && <span className="tc-muted"> ({fmt(c.best)})</span>}
                </td>
              ))}
              <td className="tc-num">
                <b>{fmt(r.average)}</b>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="tc-muted">Số trong ngoặc: điểm cao nhất sau khi em làm lại.</p>
    </div>
  );
}
