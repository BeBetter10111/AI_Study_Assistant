import { useEffect, useState } from "react";
import Icon from "../../components/Icons";
import { getErrorMessage } from "../../services/api";
import { getBadges, getCoinHistory } from "../../services/practice";
import { StatsBar } from "./common";
import "./practice.css";

const BADGE_ICON = { spark: "sparkle", medal: "trophy", crown: "trophy", mountain: "trophy", bolt: "bulb",
  target: "check", heart: "flame", flame: "flame" };
const REASON = { solve: "Giải bài", streak_bonus: "Thưởng chuỗi", badge: "Huy hiệu", shop: "Đổi quà", adjust: "Điều chỉnh" };

export default function AchievementsPage({ stats }) {
  const [badges, setBadges] = useState(null);
  const [coins, setCoins] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([getBadges(), getCoinHistory()])
      .then(([b, c]) => {
        if (cancelled) return;
        setBadges(b.data);
        setCoins(c.data);
      })
      .catch((err) => !cancelled && setError(getErrorMessage(err, "Không tải được thành tích.")));
    return () => {
      cancelled = true;
    };
  }, [stats?.coins]);

  const earned = badges?.filter((b) => b.earned).length ?? 0;
  const streak = stats?.streak;

  return (
    <div className="page page--wide">
      <header className="page-head">
        <h1 className="page-title">Thành tích</h1>
        <p className="page-sub">Xu chỉ đến từ việc học thật: lần giải đúng đầu tiên của mỗi bài và các mốc chuỗi ngày.</p>
      </header>

      <StatsBar stats={stats} />
      {streak && (
        <div className="streak-card card card-pad">
          <div>
            <div className="card-title">Chuỗi dài nhất: {streak.longest} ngày</div>
            <div className="card-sub">
              {streak.next_milestone
                ? `Còn ${streak.next_milestone - streak.current} ngày nữa đến mốc ${streak.next_milestone} ngày (+${streak.next_bonus} xu).`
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

      <h2 className="section-title">Lịch sử xu</h2>
      {coins && coins.length === 0 && <p className="page-sub">Chưa có giao dịch nào. Giải bài đầu tiên để nhận xu!</p>}
      {coins && coins.length > 0 && (
        <div className="card">
          <table className="coin-table">
            <thead>
              <tr><th>Ngày</th><th>Nội dung</th><th className="num">Xu</th></tr>
            </thead>
            <tbody>
              {coins.map((c, i) => (
                <tr key={i}>
                  <td>{new Date(c.date).toLocaleDateString("vi-VN")}</td>
                  <td>{c.note || REASON[c.reason] || c.reason}</td>
                  <td className={`num ${c.amount >= 0 ? "pos" : "neg"}`}>{c.amount > 0 ? "+" : ""}{c.amount}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
