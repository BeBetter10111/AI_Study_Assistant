import Icon from "../../components/Icons";
import { DIFFICULTY, VERDICT_TEXT, VERDICT_TONE } from "./labels";

import { useT } from "../../i18n/useT";
export function DifficultyBadge({ value }) {
  const t = useT();
  const d = DIFFICULTY[value] || { text: value, tone: "" };
  return <span className={`badge badge--${d.tone}`}>{t(d.text)}</span>;
}

export function VerdictBadge({ verdict, label }) {
  const t = useT();
  if (!verdict) return null;
  return (
    <span className={`badge badge--${VERDICT_TONE[verdict] ?? ""}`} title={verdict}>
      {label || t(VERDICT_TEXT[verdict] || verdict)}
    </span>
  );
}


const hoursLeft = (seconds) => {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  return h > 0 ? `${h}h ${m}m` : `${m}m`;
};

export function StatsBar({ stats, compact = false }) {
  const t = useT();
  if (!stats) return <div className="stats-bar stats-bar--loading" aria-hidden="true" />;
  const { streak, level, solved } = stats;
  const atRisk = streak.current > 0 && !streak.today_done;
  return (
    <div className={`stats-bar${compact ? " stats-bar--compact" : ""}`}>
      <div className={`stat stat--streak${streak.today_done ? " is-lit" : ""}`}>
        <Icon name="flame" size={22} />
        <div>
          <div className="stat-value">{t("{n} days", { n: streak.current })}</div>
          <div className="stat-label">
            {streak.today_done
              ? t("Streak kept today")
              : atRisk
                ? t("Solve 1 problem within {time} to keep your streak", { time: hoursLeft(streak.seconds_left_today) })
                : t("Solve 1 problem to start a streak")}
          </div>
        </div>
      </div>
      {level && (
        <div className="stat stat--level" title={t("The AI assistant adjusts your level based on results: cleanly solving problems at your level moves you up, getting stuck moves you down")}>
          <Icon name="sparkle" size={22} />
          <div>
            <div className="stat-value">{level.label}</div>
            <div className="stat-label">{t("AI-assessed level")}</div>
          </div>
        </div>
      )}
      {!compact && (
        <div className="stat">
          <Icon name="check" size={22} />
          <div>
            <div className="stat-value">{t("{n} problems", { n: solved.total })}</div>
            <div className="stat-label">
              {t("{easy} easy · {medium} med · {hard} hard", solved)}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
