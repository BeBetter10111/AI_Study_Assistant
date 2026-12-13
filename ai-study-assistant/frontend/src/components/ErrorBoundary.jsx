import { Component } from "react";
import { getLanguage, translate } from "../i18n/language";

// Last line of defence: a rendering error anywhere used to unmount the whole app (React's default), leaving a
// blank white page with the cause only in the browser console. Show the error and a way out instead.
export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    console.error("UI crashed:", error, info?.componentStack);
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    const resetSession = () => {
      try {
        localStorage.removeItem("auth_token");
        localStorage.removeItem("auth_email");
      } catch {
        /* storage unavailable */
      }
      window.location.hash = "";
      window.location.reload();
    };
    const t = (text) => translate(getLanguage(), text); // outside LanguageProvider: read the saved choice
    return (
      <div role="alert" style={{ maxWidth: 560, margin: "12vh auto", padding: "0 20px", fontFamily: "system-ui, sans-serif" }}>
        <h1 style={{ fontSize: 22, fontWeight: 600, margin: "0 0 8px" }}>{t("The page failed to render")}</h1>
        <p style={{ margin: "0 0 12px", color: "#6f6e68" }}>
          {t(
            "Reload the page. If the error keeps happening, try logging out and back in; the error details below help fix it faster.",
          )}
        </p>
        <pre style={{ whiteSpace: "pre-wrap", background: "#f4f2ea", color: "#b3261e", padding: 12, borderRadius: 10, fontSize: 13 }}>
          {String(error?.message || error)}
        </pre>
        <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
          <button type="button" onClick={() => window.location.reload()}>{t("Reload page")}</button>
          <button type="button" onClick={resetSession}>{t("Log out and reload")}</button>
        </div>
      </div>
    );
  }
}
