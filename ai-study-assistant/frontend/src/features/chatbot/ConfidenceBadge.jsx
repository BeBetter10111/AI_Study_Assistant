import { useState } from "react";

import { useT } from "../../i18n/useT";
const LABEL = {
  high: { text: "High confidence", tone: "ok" },
  medium: { text: "Medium confidence", tone: "warn" },
  low: { text: "Low confidence", tone: "err" },
};

// Groundedness of the answer in the retrieved passages (see backend app/rag/verification.py). It is a heuristic
// estimate, not a proof of correctness, so low confidence means "double-check the cited sources".
export default function ConfidenceBadge({ confidence, label, unsupportedClaims = [], invalidCitations = [] }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const info = LABEL[label];
  if (!info || confidence == null) return null;
  const hasDetails = unsupportedClaims.length > 0 || invalidCitations.length > 0;
  return (
    <div className="confidence">
      <button
        type="button"
        className={`badge badge--${info.tone} confidence-btn`}
        onClick={() => hasDetails && setOpen((v) => !v)}
        aria-expanded={hasDetails ? open : undefined}
        title={t("How strongly the document passages support this answer")}
      >
        {t(info.text)}: {Math.round(confidence * 100)}%{hasDetails ? (open ? " ▴" : " ▾") : ""}
      </button>
      {open && (
        <div className="confidence-detail">
          {unsupportedClaims.length > 0 && (
            <>
              <p className="field-hint">{t("Sentences without clear supporting evidence in the documents:")}</p>
              <ul>
                {unsupportedClaims.map((c, i) => (
                  <li key={i}>{c}</li>
                ))}
              </ul>
            </>
          )}
          {invalidCitations.length > 0 && (
            <p className="field-hint">{t("Missing citations:")} {invalidCitations.map((n) => `[${n}]`).join(", ")}</p>
          )}
        </div>
      )}
    </div>
  );
}
