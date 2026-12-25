import { useEffect, useState } from "react";
import { getErrorMessage, teacherApi } from "../../services/api";
import ExamAdvice from "./ExamAdvice";
import { LEVEL_NAMES, fmt } from "./labels";

import { msg } from "../../i18n/language";
import { useT } from "../../i18n/useT";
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
  const t = useT();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    teacherApi
      .examStats(examId)
      .then((r) => setData(r.data))
      .catch((err) => setError(getErrorMessage(err, t("Không tải được thống kê."))));
  }, [examId, t]);

  if (error) return <p className="note note--err">{error}</p>;
  if (!data) return <p className="tc-muted">{t("Đang tải thống kê…")}</p>;
  const s = data.summary;
  const maxBand = Math.max(1, ...data.bands.map((b) => b.count));

  return (
    <div className="tc-stats">
      <div className="tc-kpis">
        <div className="tc-kpi">
          <span>{t("Đã làm")}</span>
          <b>
            {s.done}/{s.class_size}
          </b>
        </div>
        <div className="tc-kpi">
          <span>{t("Điểm TB (lần đầu)")}</span>
          <b>{fmt(s.average)}</b>
        </div>
        <div className="tc-kpi">
          <span>{t("Điểm TB (cao nhất)")}</span>
          <b>{fmt(s.average_best)}</b>
        </div>
        <div className="tc-kpi">
          <span>{t("Cao nhất / thấp nhất")}</span>
          <b>
            {fmt(s.highest)} / {fmt(s.lowest)}
          </b>
        </div>
      </div>

      <div className="tc-two">
        <div className="card card-pad">
          <h3 className="tc-h3">{t("Phổ điểm (lần đầu)")}</h3>
          {data.bands.map((b) => (
            <div key={b.code} className="tc-bar-row">
              <span>{b.label}</span>
              <Bar value={b.count} max={maxBand} label={t("{n} em", { n: b.count })} />
              <b>{t("{n} em", { n: b.count })}</b>
            </div>
          ))}
        </div>
        <div className="card card-pad">
          <h3 className="tc-h3">{t("Tỷ lệ đạt theo mức độ")}</h3>
          {data.levels.map((l) => (
            <div key={l.level} className="tc-bar-row">
              <span>{t(LEVEL_NAMES[l.level])}</span>
              <Bar value={l.success} />
              <b>{fmt(l.success)}%</b>
            </div>
          ))}
          <h3 className="tc-h3">{t("Theo chủ đề")}</h3>
          {data.topics.map((tp) => (
            <div key={tp.topic} className="tc-bar-row">
              <span>{tp.topic}</span>
              <Bar value={tp.success} />
              <b>{fmt(tp.success)}%</b>
            </div>
          ))}
        </div>
      </div>

      <div className="card card-pad">
        <h3 className="tc-h3">{t("Từng câu (lần làm đầu tiên)")}</h3>
        <table className="tc-grid">
          <thead>
            <tr>
              <th>{t("Câu")}</th>
              <th>{t("Mức")}</th>
              <th>{t("Nội dung")}</th>
              <th>{t("Tỷ lệ làm đúng")}</th>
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
        <p className="tc-muted">{t("Câu tô màu: dưới 50% học sinh làm đúng — nên ôn lại nội dung này.")}</p>
      </div>

      <div className="card card-pad">
        <h3 className="tc-h3">{t("Học sinh")}</h3>
        <table className="tc-grid">
          <thead>
            <tr>
              <th>{t("Học sinh")}</th>
              <th>{t("Lần đầu")}</th>
              <th>{t("Cao nhất")}</th>
              <th>{t("Số lần làm")}</th>
            </tr>
          </thead>
          <tbody>
            {data.pupils.map((p) => (
              <tr key={p.id}>
                <td>
                  {p.avatar} {p.name}
                </td>
                <td className="tc-num">{p.first === null ? <span className="tc-muted">{t("Chưa làm")}</span> : fmt(p.first)}</td>
                <td className="tc-num">{fmt(p.best)}</td>
                <td className="tc-num">{p.attempts}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <ExamAdvice examId={examId} />
    </div>
  );
}

// Every pupil × every published test (first score, best in brackets) and each pupil's average.
export function ClassStats() {
  const t = useT();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [semester, setSemester] = useState("");

  useEffect(() => {
    setData(null);
    teacherApi
      .classStats(semester ? Number(semester) : undefined)
      .then((r) => setData(r.data))
      .catch((err) => setError(getErrorMessage(err, t("Không tải được bảng điểm."))));
  }, [semester, t]);

  const picker = (
    <div className="tc-toolbar tc-toolbar--plain">
      <b>{t("Bảng điểm")}</b>
      <select className="input input--sm" value={semester} onChange={(e) => setSemester(e.target.value)} aria-label={t("Học kỳ")}>
        <option value="">{t("Cả năm")}</option>
        <option value="1">{t("Học kỳ I")}</option>
        <option value="2">{t("Học kỳ II")}</option>
      </select>
    </div>
  );
  if (error) return <p className="note note--err">{error}</p>;
  if (!data)
    return (
      <div className="card card-pad">
        {picker}
        <p className="tc-muted">{t("Đang tải bảng điểm…")}</p>
      </div>
    );
  if (!data.exams.length)
    return (
      <div className="card card-pad">
        {picker}
        <p className="tc-muted">
          {semester ? t("Chưa có đề nào được giao trong học kỳ này.") : t("Chưa có đề nào được giao cho lớp.")}
        </p>
      </div>
    );
  return (
    <div className="card card-pad tc-scroll">
      {picker}
      <table className="tc-grid">
        <thead>
          <tr>
            <th>{t("Học sinh")}</th>
            {data.exams.map((e) => (
              <th key={e.id}>{e.title}</th>
            ))}
            <th>{semester ? t("TB lần đầu (học kỳ)") : t("TB lần đầu")}</th>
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
      <p className="tc-muted">{t("Số trong ngoặc: điểm cao nhất sau khi em làm lại.")}</p>
    </div>
  );
}

const MASTERY_NAMES = { weak: msg("Chưa vững"), learning: msg("Đang tiến bộ"), strong: msg("Thành thạo") };

// Each pupil's mức thành thạo per practice topic (Elo, app/kids/elo.py): the share of the topic's questions the pupil
// is expected to get right now, from every practice answer so far, counting how hard each question is.
export function ClassMastery() {
  const t = useT();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    teacherApi
      .classMastery()
      .then((r) => setData(r.data))
      .catch((err) => setError(getErrorMessage(err, t("Không tải được mức thành thạo."))));
  }, [t]);

  return (
    <div className="card card-pad">
      <h3 className="card-title">{t("Mức thành thạo theo chủ đề (bài luyện tập)")}</h3>
      <p className="tc-muted">
        {t("Ước tính từ mọi bài luyện tập các em đã làm trên ứng dụng, có tính câu khó hay dễ: em sẽ làm đúng khoảng bao nhiêu phần trăm các câu của chủ đề nếu làm ngay bây giờ. Chỉ hiện khi em đã làm ít nhất 5 bài của chủ đề.")}
      </p>
      {error && <p className="note note--err">{error}</p>}
      {!error && !data && <p className="tc-muted">{t("Đang tải…")}</p>}
      {data && !data.topics.length && (
        <p className="tc-muted">{t("Chưa em nào luyện đủ bài để ước tính mức thành thạo.")}</p>
      )}
      {data && data.topics.length > 0 && (
        <div className="tc-scroll">
          <table className="tc-grid tc-mastery">
            <thead>
              <tr>
                <th>{t("Học sinh")}</th>
                {data.topics.map((tp) => (
                  <th key={tp.topic}>{tp.label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r) => (
                <tr key={r.id}>
                  <td>
                    {r.avatar} {r.name}
                  </td>
                  {r.cells.map((c) => (
                    <td
                      key={c.topic}
                      className={`tc-num${c.level ? ` tc-mastery--${c.level}` : ""}`}
                      title={c.level ? t("{level} · từ {n} bài", { level: t(MASTERY_NAMES[c.level]), n: c.answers }) : t("Chưa đủ bài")}
                    >
                      {c.percent === null ? "–" : `${c.percent}%`}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <th>{t("Cả lớp")}</th>
                {data.topics.map((tp) => (
                  <td key={tp.topic} className="tc-num">
                    <b>{tp.average === null ? "–" : `${tp.average}%`}</b>
                    <span className="tc-muted"> · {t("{n} em", { n: tp.pupils })}</span>
                    {tp.weak > 0 && <span className="tc-mastery-weak"> · {t("{n} em chưa vững", { n: tp.weak })}</span>}
                  </td>
                ))}
              </tr>
            </tfoot>
          </table>
        </div>
      )}
      <p className="tc-muted">
        <span className="tc-mastery-key tc-mastery--strong">{t("Thành thạo ≥ 80%")}</span>{" "}
        <span className="tc-mastery-key tc-mastery--learning">{t("Đang tiến bộ 50–79%")}</span>{" "}
        <span className="tc-mastery-key tc-mastery--weak">{t("Chưa vững < 50%")}</span>
      </p>
    </div>
  );
}
