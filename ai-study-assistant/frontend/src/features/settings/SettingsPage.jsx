import { useState } from "react";
import { changePassword, getErrorMessage } from "../../services/api";
import { getThemePreference, setThemePreference } from "../../theme";

import { msg } from "../../i18n/language";
import LanguageSwitch from "../../i18n/LanguageSwitch";
import { useT } from "../../i18n/useT";
const THEMES = [
  { key: "light", label: msg("Light") },
  { key: "dark", label: msg("Dark") },
  { key: "system", label: msg("System") },
];

const MAX_PASSWORD_BYTES = 72; // bcrypt limit, matching the backend.

const EMPTY_FORM = { current: "", next: "", confirm: "" };

export default function SettingsPage({ onPasswordChanged, onLogout }) {
  const t = useT();
  const [theme, setTheme] = useState(getThemePreference);
  const [pwOpen, setPwOpen] = useState(false);
  const [form, setForm] = useState(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [done, setDone] = useState(false);

  const chooseTheme = (key) => {
    setThemePreference(key);
    setTheme(key);
  };

  const setField = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));

  const closeForm = () => {
    setPwOpen(false);
    setForm(EMPTY_FORM);
    setError(null);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (saving) return;
    setDone(false);

    if (!form.current || !form.next) {
      setError(t("Please enter your current password and new password."));
      return;
    }
    if (form.next.length < 8) {
      setError(t("New password must be at least 8 characters."));
      return;
    }
    if (new TextEncoder().encode(form.next).length > MAX_PASSWORD_BYTES) {
      setError(t("New password is too long (maximum 72 bytes)."));
      return;
    }
    if (form.next !== form.confirm) {
      setError(t("Passwords do not match."));
      return;
    }

    setSaving(true);
    setError(null);
    try {
      const res = await changePassword(form.current, form.next, form.confirm);
      onPasswordChanged(res.data.access_token);
      setDone(true);
      closeForm();
    } catch (err) {
      setError(getErrorMessage(err, t("Could not change password. Please try again.")));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="page">
      <header className="page-head">
        <h1 className="page-title">{t("Settings")}</h1>
        <p className="page-sub">{t("Manage your account and appearance.")}</p>
      </header>

      <section className="card card-pad">
        <h2 className="card-title">{t("Account")}</h2>
        <p className="card-sub">{t("Manage sign-in and security settings.")}</p>

        <div style={{ marginTop: 12 }}>
          <div className="setting-row">
            <div>
              <div className="setting-name">{t("Account status")}</div>
              <div className="setting-desc">{t("Your account is active.")}</div>
            </div>
            <span className="badge badge--ok">{t("Active")}</span>
          </div>

          <div className="setting-row">
            <div>
              <div className="setting-name">{t("Password")}</div>
              <div className="setting-desc">{t("Change your sign-in password.")}</div>
            </div>
            {!pwOpen && (
              <button
                type="button"
                className="btn"
                onClick={() => {
                  setDone(false);
                  setPwOpen(true);
                }}
              >
                {t("Change password")}
              </button>
            )}
          </div>

          {done && !pwOpen && (
            <p className="note note--ok" role="status" style={{ marginBottom: 16 }}>
              {t("Password changed. Other devices will need to sign in again.")}
            </p>
          )}

          {pwOpen && (
            <form className="pw-form" onSubmit={handleSubmit} noValidate>
              <div className="field">
                <label className="label" htmlFor="pw-current">
                  {t("Current password")}
                </label>
                <input
                  id="pw-current"
                  className="input"
                  type="password"
                  value={form.current}
                  onChange={setField("current")}
                  autoComplete="current-password"
                  autoFocus
                />
              </div>
              <div className="form-grid">
                <div className="field">
                  <label className="label" htmlFor="pw-new">
                    {t("New password")}
                  </label>
                  <input
                    id="pw-new"
                    className="input"
                    type="password"
                    value={form.next}
                    onChange={setField("next")}
                    autoComplete="new-password"
                  />
                  <span className="field-hint">{t("At least 8 characters.")}</span>
                </div>
                <div className="field">
                  <label className="label" htmlFor="pw-confirm">
                    {t("Confirm new password")}
                  </label>
                  <input
                    id="pw-confirm"
                    className="input"
                    type="password"
                    value={form.confirm}
                    onChange={setField("confirm")}
                    autoComplete="new-password"
                  />
                </div>
              </div>
              {error && (
                <p className="note note--err" role="alert">
                  {error}
                </p>
              )}
              <div className="actions">
                <button type="submit" className="btn btn--primary" disabled={saving}>
                  {saving ? t("Saving…") : t("Update password")}
                </button>
                <button type="button" className="btn" onClick={closeForm} disabled={saving}>
                  {t("Cancel")}
                </button>
              </div>
            </form>
          )}

          <div className="setting-row">
            <div>
              <div className="setting-name" style={{ color: "var(--danger)" }}>
                {t("Log out")}
              </div>
              <div className="setting-desc">{t("Log out of your account on this device.")}</div>
            </div>
            <button type="button" className="btn btn--danger" onClick={onLogout}>
              {t("Log out")}
            </button>
          </div>
        </div>
      </section>

      <section className="card card-pad">
        <div className="setting-row" style={{ padding: 0 }}>
          <div>
            <h2 className="card-title">{t("Appearance")}</h2>
            <p className="card-sub">{t("Choose the application theme.")}</p>
          </div>
          <div className="segmented" role="group" aria-label={t("Appearance")}>
            {THEMES.map((tp) => (
              <button key={tp.key} type="button" aria-pressed={theme === tp.key} onClick={() => chooseTheme(tp.key)}>
                {t(tp.label)}
              </button>
            ))}
          </div>
        </div>
      </section>

      <section className="card card-pad">
        <div className="setting-row" style={{ padding: 0 }}>
          <div>
            <h2 className="card-title">{t("Ngôn ngữ / Language")}</h2>
            <p className="card-sub">{t("Ngôn ngữ giao diện. Màn hình học của trẻ em luôn bằng tiếng Việt.")}</p>
          </div>
          <LanguageSwitch full />
        </div>
      </section>
    </div>
  );
}
