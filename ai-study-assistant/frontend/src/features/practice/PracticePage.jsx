import { useEffect, useMemo, useState } from "react";
import Icon from "../../components/Icons";
import { getErrorMessage } from "../../services/api";
import { getLevel, listProblems } from "../../services/practice";
import { DifficultyBadge, StatsBar } from "./common";
import "./practice.css";

const FILTERS = [
  { key: "all", label: "Tất cả" },
  { key: "easy", label: "Dễ" },
  { key: "medium", label: "Trung bình" },
  { key: "hard", label: "Khó" },
];

const STATUS_ICON = {
  solved: { icon: "check", label: "Đã giải", cls: "is-solved" },
  attempted: { icon: "clock", label: "Đang làm", cls: "is-attempted" },
  new: { icon: "code", label: "Chưa làm", cls: "" },
};

export default function PracticePage({ stats, onOpenProblem }) {
  const [problems, setProblems] = useState(null);
  const [error, setError] = useState(null);
  const [difficulty, setDifficulty] = useState("all");
  const [topic, setTopic] = useState("");
  const [hideSolved, setHideSolved] = useState(false);

  const [recommended, setRecommended] = useState(null);

  useEffect(() => {
    let cancelled = false;
    listProblems()
      .then((res) => !cancelled && setProblems(res.data))
      .catch((err) => !cancelled && setError(getErrorMessage(err, "Không tải được danh sách bài.")));
    // The RL agent picks the next problem for the learner's current level.
    getLevel()
      .then((res) => !cancelled && setRecommended(res.data.recommended))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [stats?.level?.level]);

  const topics = useMemo(
    () => [...new Set((problems || []).flatMap((p) => p.topics))].sort(),
    [problems]
  );

  const visible = (problems || []).filter(
    (p) =>
      (difficulty === "all" || p.difficulty === difficulty) &&
      (!topic || p.topics.includes(topic)) &&
      (!hideSolved || p.my_status !== "solved")
  );
  const solvedCount = (problems || []).filter((p) => p.my_status === "solved").length;
  const next = recommended;

  return (
    <div className="page page--wide">
      <header className="page-head">
        <h1 className="page-title">Phòng luyện code</h1>
        <p className="page-sub">Nộp sai không sao: trợ lý chỉ ra chỗ sai, gợi ý từng bước (kèm tài liệu của bạn) và chọn bài tiếp theo vừa với trình độ.</p>
      </header>

      <StatsBar stats={stats} />

      {next && (
        <button type="button" className="next-up" onClick={() => onOpenProblem(next.slug)}>
          <Icon name="play" size={18} />
          <span className="next-up-text">
            <span className="next-up-label">
              {next.reason === "in_progress" ? "Làm tiếp bài đang dở" : "Trợ lý gợi ý cho trình độ của bạn"}
              {stats?.streak && !stats.streak.today_done ? " · giữ chuỗi hôm nay" : ""}
            </span>
            <span className="next-up-title">{next.title}</span>
          </span>
          <DifficultyBadge value={next.difficulty} />
        </button>
      )}

      <div className="pr-toolbar">
        <div className="segmented" role="group" aria-label="Lọc theo độ khó">
          {FILTERS.map((f) => (
            <button key={f.key} type="button" aria-pressed={difficulty === f.key} onClick={() => setDifficulty(f.key)}>
              {f.label}
            </button>
          ))}
        </div>
        {topics.length > 0 && (
          <select className="input pr-select" value={topic} onChange={(e) => setTopic(e.target.value)} aria-label="Chủ đề">
            <option value="">Mọi chủ đề</option>
            {topics.map((t) => (
              <option key={t} value={t}>{t}</option>
            ))}
          </select>
        )}
        <label className="pr-check">
          <input type="checkbox" checked={hideSolved} onChange={(e) => setHideSolved(e.target.checked)} />
          Ẩn bài đã giải
        </label>
        {problems && <span className="pr-count">{solvedCount}/{problems.length} đã giải</span>}
      </div>

      {error && <div className="note note--err">{error}</div>}
      {!problems && !error && <p className="page-sub"><span className="spinner" /> Đang tải…</p>}
      {problems && problems.length === 0 && (
        <div className="card card-pad"><p className="page-sub">Chưa có bài nào được xuất bản. Quay lại sau nhé!</p></div>
      )}

      {visible.length > 0 && (
        <ul className="problem-list">
          {visible.map((p) => {
            const st = STATUS_ICON[p.my_status] || STATUS_ICON.new;
            return (
              <li key={p.slug}>
                <button type="button" className={`problem-row ${st.cls}`} onClick={() => onOpenProblem(p.slug)}>
                  <span className="problem-status" title={st.label} aria-label={st.label}>
                    <Icon name={st.icon} size={16} />
                  </span>
                  <span className="problem-main">
                    <span className="problem-title">{p.title}</span>
                    {p.topics.length > 0 && (
                      <span className="problem-tags">
                        {p.topics.map((t) => <span key={t} className="tag">{t}</span>)}
                      </span>
                    )}
                  </span>
                  <span className="problem-solvers" title="Số thành viên đã giải">{p.solvers} người giải</span>
                  <DifficultyBadge value={p.difficulty} />
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {problems && problems.length > 0 && visible.length === 0 && <p className="page-sub">Không có bài nào khớp bộ lọc.</p>}
    </div>
  );
}
