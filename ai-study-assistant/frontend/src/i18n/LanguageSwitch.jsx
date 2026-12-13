import { useLanguage, useT } from "./useT";

const OPTIONS = [
  ["vi", "VI", "Tiếng Việt"],
  ["en", "EN", "English"],
];

// VI | EN switch for the grown-up screens. `full` shows the language names (Settings), otherwise the short codes.
export default function LanguageSwitch({ full = false, className = "" }) {
  const t = useT();
  const { lang, setLang } = useLanguage();
  return (
    <div className={`segmented ${className}`.trim()} role="group" aria-label={t("Ngôn ngữ / Language")}>
      {OPTIONS.map(([key, short, name]) => (
        <button key={key} type="button" aria-pressed={lang === key} title={name} lang={key} onClick={() => setLang(key)}>
          {full ? name : short}
        </button>
      ))}
    </div>
  );
}
