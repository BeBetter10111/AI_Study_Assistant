import Icon from "../../components/Icons";
import { DIFFICULTY, VERDICT_TEXT, VERDICT_TONE } from "./labels";

export function DifficultyBadge({ value }) {
  const d = DIFFICULTY[value] || { text: value, tone: "" };
  return <span className={`badge badge--${d.tone}`}>{d.text}</span>;
}

export function VerdictBadge({ verdict, label }) {
  if (!verdict) return null;
  return (
    <span className={`badge badge--${VERDICT_TONE[verdict] ?? ""}`} title={verdict}>
      {label || VERDICT_TEXT[verdict] || verdict}
    </span>
  );
}


const hoursLeft = (seconds) => {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  return h > 0 ? `${h} giờ ${m} phút` : `${m} phút`;
};

export function StatsBar({ stats, compact = false }) {
  if (!stats) return <div className="stats-bar stats-bar--loading" aria-hidden="true" />;
  const { streak, level, solved } = stats;
  const atRisk = streak.current > 0 && !streak.today_done;
  return (
    <div className={`stats-bar${compact ? " stats-bar--compact" : ""}`}>
      <div className={`stat stat--streak${streak.today_done ? " is-lit" : ""}`}>
        <Icon name="flame" size={22} />
        <div>
          <div className="stat-value">{streak.current} ngày</div>
          <div className="stat-label">
            {streak.today_done
              ? "Đã giữ chuỗi hôm nay"
              : atRisk
                ? `Giải 1 bài trong ${hoursLeft(streak.seconds_left_today)} để giữ chuỗi`
                : "Giải 1 bài để bắt đầu chuỗi"}
          </div>
        </div>
      </div>
      {level && (
        <div className="stat stat--level" title="Trợ lý AI điều chỉnh trình độ theo kết quả: giải gọn bài đúng sức thì lên, bế tắc thì xuống">
          <Icon name="sparkle" size={22} />
          <div>
            <div className="stat-value">{level.label}</div>
            <div className="stat-label">Trình độ do AI đánh giá</div>
          </div>
        </div>
      )}
      {!compact && (
        <div className="stat">
          <Icon name="check" size={22} />
          <div>
            <div className="stat-value">{solved.total} bài</div>
            <div className="stat-label">
              {solved.easy} dễ · {solved.medium} TB · {solved.hard} khó
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
