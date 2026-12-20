import { useState } from "react";
import { resetPassword } from "../../services/api";
import { authStyles as styles } from "./authStyles";
import AuthFooterLinks from "./AuthFooterLinks";

import { useT } from "../../i18n/useT";
const MIN_LENGTH = 8;
const MAX_BYTES = 72; // bcrypt limit, matching the backend.

// Step 3: set a new password (accessible only after the code has been verified).
export default function ResetPasswordPage({ resetToken, onSuccess, onSessionExpired, onGoLogin, onGoSignup }) {
  const t = useT();
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState(null);
  const [isLoading, setIsLoading] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (isLoading) return;
    setError(null);

    if (password.length < MIN_LENGTH) {
      setError(t("Password must be at least {n} characters.", { n: MIN_LENGTH }));
      return;
    }
    if (new TextEncoder().encode(password).length > MAX_BYTES) {
      setError(t("Password must be at most {n} bytes.", { n: MAX_BYTES }));
      return;
    }
    if (password !== confirm) {
      setError(t("Passwords do not match."));
      return;
    }

    setIsLoading(true);
    try {
      await resetPassword(resetToken, password, confirm);
      onSuccess();
    } catch (err) {
      const detail = err.response?.data?.detail;
      const message = Array.isArray(detail) ? detail[0]?.msg : detail;
      // Reset session expired / code already used -> return to step 1.
      if (err.response?.status === 400 && /session/i.test(message || "")) {
        onSessionExpired(message);
        return;
      }
      setError(message || t("Could not reset password. Please try again."));
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div style={styles.page}>
      <h1 style={styles.appTitle}>{t("AI Study Assistant")}</h1>
      <div style={styles.card}>
        <h2 style={styles.cardTitle}>{t("Resetting your password")}</h2>
        <p style={styles.cardSubtitle}>{t("Enter your new password below to proceed")}</p>

        <form onSubmit={handleSubmit} style={styles.form}>
          <div style={styles.fieldGroup}>
            <label style={styles.label}>{t("Password")}</label>
            <input
              style={styles.input}
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="new-password"
              disabled={isLoading}
              autoFocus
            />
          </div>

          <div style={styles.fieldGroup}>
            <label style={styles.label}>{t("Confirm Password")}</label>
            <input
              style={styles.input}
              type="password"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              autoComplete="new-password"
              disabled={isLoading}
            />
          </div>

          {error && <p style={styles.error}>{error}</p>}

          <button type="submit" style={styles.submitButton} disabled={isLoading}>
            {isLoading ? "Updating…" : "Reset Password"}
          </button>
        </form>

        <AuthFooterLinks onGoLogin={onGoLogin} onGoSignup={onGoSignup} />
      </div>
    </div>
  );
}
