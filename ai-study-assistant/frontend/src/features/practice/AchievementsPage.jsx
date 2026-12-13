import { useEffect, useState } from "react";
import Icon from "../../components/Icons";
import { getErrorMessage } from "../../services/api";
import { getBadges } from "../../services/practice";
import { StatsBar } from "./common";
import "./practice.css";

import { useT } from "../../i18n/useT";
const BADGE_ICON = { spark: "sparkle", medal: "trophy", crown: "trophy", mountain: "trophy", bolt: "bulb",
  target: "check", heart: "flame", flame: "flame" };

export default function AchievementsPage({ stats }) {
  const t = useT();
  const [badges, setBadges] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    let cancelled = false;
    getBadges()
      .then((b) => !cancelled && setBadges(b.data))
      .catch((err) => !cancelled && setError(getErrorMessage(err, t("Couldn't load achievements."))));
    return () => {
      cancelled = true;
    };
  }, [stats?.solved?.total, t]);

  const earned = badges?.filter((b) => b.earned).length ?? 0;
  const streak = stats?.streak;

  return (
    <div className="page page--wide">
      <header className="page-head">
        <h1 className="page-title">{t("Achievements")}</h1>
        <p className="page-sub">{t("Your practice streak, badges and coding level, assessed by the AI assistant from your own results.")}</p>
      </header>

      <StatsBar stats={stats} />
      {streak && (
        <div className="streak-card card card-pad">
          <div>
            <div className="card-title">{t("Longest streak: {n} days", { n: streak.longest })}</div>
            <div className="card-sub">
              {streak.next_milestone
                ? t("{n} more days until the {goal}-day streak badge.", { n: streak.next_milestone - streak.current, goal: streak.next_milestone })
                : t("You've passed every streak milestone!")}
            </div>
          </div>
          {streak.next_milestone && (
            <div className="progress" aria-label={t("Progress to the next streak milestone")}>
              <div style={{ width: `${Math.min(100, (streak.current / streak.next_milestone) * 100)}%` }} />
            </div>
          )}
        </div>
      )}

      {error && <div className="note note--err">{error}</div>}

      <h2 className="section-title">{t("Badges")} {badges && <span className="section-count">{earned}/{badges.length}</span>}</h2>
      {!badges && !error && <p className="page-sub"><span className="spinner" /> {t("Loading…")}</p>}
      {badges && (
        <ul className="badge-grid">
          {badges.map((b) => (
            <li key={b.code} className={`badge-card${b.earned ? " is-earned" : ""}`} title={b.description}>
              <span className="badge-icon"><Icon name={b.earned ? BADGE_ICON[b.icon] || "trophy" : "lock"} size={22} /></span>
              <span className="badge-name">{b.name}</span>
              <span className="badge-desc">{b.description}</span>
              {b.earned && b.awarded_at && (
                <span className="badge-date">{new Date(b.awarded_at).toLocaleDateString("en-US")}</span>
              )}
            </li>
          ))}
        </ul>
      )}

    </div>
  );
}
