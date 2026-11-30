import { useEffect, useState } from "react";
import Icon from "../../components/Icons";
import { getErrorMessage } from "../../services/api";
import { getBadges } from "../../services/practice";
import { StatsBar } from "./common";
import "./practice.css";

const BADGE_ICON = { spark: "sparkle", medal: "trophy", crown: "trophy", mountain: "trophy", bolt: "bulb",
  target: "check", heart: "flame", flame: "flame" };

export default function AchievementsPage({ stats }) {
  const [badges, setBadges] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    let cancelled = false;
    getBadges()
      .then((b) => !cancelled && setBadges(b.data))
      .catch((err) => !cancelled && setError(getErrorMessage(err, "Không tải được thành tích.")));
    return () => {
      cancelled = true;
    };
  }, [stats?.solved?.total]);

  const earned = badges?.filter((b) => b.earned).length ?? 0;
  const streak = stats?.streak;

  return (
    <div className="page page--wide">
      <header className="page-head">
        <h1 className="page-title">Thành tích</h1>
        <p className="page-sub">Chuỗi ngày luyện tập, huy hiệu và trình độ luyện code do trợ lý AI đánh giá từ chính kết quả của bạn.</p>
      </header>

      <StatsBar stats={stats} />
      {streak && (
        <div className="streak-card card card-pad">
          <div>
            <div className="card-title">Chuỗi dài nhất: {streak.longest} ngày</div>
            <div className="card-sub">
              {streak.next_milestone
                ? `Còn ${streak.next_milestone - streak.current} ngày nữa đến huy hiệu chuỗi ${streak.next_milestone} ngày.`
                : "Bạn đã vượt mọi mốc chuỗi!"}
            </div>
          </div>
          {streak.next_milestone && (
            <div className="progress" aria-label="Tiến độ đến mốc chuỗi tiếp theo">
              <div style={{ width: `${Math.min(100, (streak.current / streak.next_milestone) * 100)}%` }} />
            </div>
          )}
        </div>
      )}

      {error && <div className="note note--err">{error}</div>}

      <h2 className="section-title">Huy hiệu {badges && <span className="section-count">{earned}/{badges.length}</span>}</h2>
      {!badges && !error && <p className="page-sub"><span className="spinner" /> Đang tải…</p>}
      {badges && (
        <ul className="badge-grid">
          {badges.map((b) => (
            <li key={b.code} className={`badge-card${b.earned ? " is-earned" : ""}`} title={b.description}>
              <span className="badge-icon"><Icon name={b.earned ? BADGE_ICON[b.icon] || "trophy" : "lock"} size={22} /></span>
              <span className="badge-name">{b.name}</span>
              <span className="badge-desc">{b.description}</span>
              {b.earned && b.awarded_at && (
                <span className="badge-date">{new Date(b.awarded_at).toLocaleDateString("vi-VN")}</span>
              )}
            </li>
          ))}
        </ul>
      )}

    </div>
  );
}
