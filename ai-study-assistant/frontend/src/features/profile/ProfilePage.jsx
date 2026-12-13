import { useState } from "react";
import Icon from "../../components/Icons";
import { getErrorMessage, updateProfile } from "../../services/api";
import { SCHOOL_SERIES } from "../../utils/library";
import { displayName, initials, roleLabel } from "../../utils/user";

import { useT } from "../../i18n/useT";
// School grade (1–12). Empty = adult learner. Any grade turns on child mode in chat: simpler, age-appropriate
// answers and safety checks.
const GRADE_OPTIONS = Array.from({ length: 12 }, (_, i) => i + 1);
const gradeLabel = (t, g) =>
  t(g <= 5 ? "Grade {g} (primary)" : g <= 9 ? "Grade {g} (lower secondary)" : "Grade {g}", { g });

const joinedText = (iso) => {
  const date = iso ? new Date(iso) : null;
  if (!date || Number.isNaN(date.getTime())) return null;
  return date.toLocaleDateString("en-US", { month: "long", year: "numeric" });
};

export default function ProfilePage({ profile, onUpdated }) {
  const t = useT();
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState({
    username: "", full_name: "", phone: "", grade_level: "", textbook_series: "",
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [saved, setSaved] = useState(false);

  if (!profile) {
    return (
      <div className="page">
        <p className="page-sub">{t("Loading profile…")}</p>
      </div>
    );
  }

  const name = displayName(profile);
  const joined = joinedText(profile.created_at);

  const startEdit = () => {
    setForm({
      username: profile.username || "",
      full_name: profile.full_name || "",
      phone: profile.phone || "",
      grade_level: profile.grade_level ? String(profile.grade_level) : "",
      textbook_series: profile.textbook_series || "",
    });
    setError(null);
    setSaved(false);
    setEditing(true);
  };

  const cancelEdit = () => {
    setEditing(false);
    setError(null);
  };

  const setField = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));

  const handleSave = async (e) => {
    e.preventDefault();
    if (saving) return;
    if (form.username.trim().length < 3) {
      setError(t("Username must be at least 3 characters."));
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const res = await updateProfile({
        username: form.username.trim(),
        full_name: form.full_name.trim(),
        phone: form.phone.trim(),
        grade_level: form.grade_level ? Number(form.grade_level) : null,
        // A series only means something for a school student.
        textbook_series: form.grade_level && form.textbook_series ? form.textbook_series : null,
      });
      onUpdated(res.data);
      setEditing(false);
      setSaved(true);
    } catch (err) {
      setError(getErrorMessage(err, t("Could not save changes. Please try again.")));
    } finally {
      setSaving(false);
    }
  };

  // View mode: show the same fields as read-only so the layout does not shift when Edit is clicked.
  const value = (field) => (editing ? form[field] : profile[field] || "");

  return (
    <div className="page">
      <header className="page-head">
        <h1 className="page-title">{t("Profile")}</h1>
        <p className="page-sub">{t("Manage your account information.")}</p>
      </header>

      <section className="card card-pad">
        <div className="profile-head">
          <span className="avatar avatar--lg">{initials(name)}</span>
          <div className="profile-id">
            <div className="profile-name">
              <span>{name}</span>
              {profile.role && <span className="badge">{roleLabel(profile.role)}</span>}
            </div>
            <div className="profile-mail">
              <Icon name="mail" size={15} />
              <span>{profile.email}</span>
            </div>
          </div>
          {!editing && (
            <button type="button" className="btn btn--primary" onClick={startEdit}>
              {t("Edit")}
            </button>
          )}
        </div>
      </section>

      <form className="card card-pad" onSubmit={handleSave} noValidate>
        <h2 className="card-title">{t("Personal information")}</h2>
        <p className="card-sub">{t("Update your name and phone number.")}</p>

        {saved && !editing && (
          <p className="note note--ok" role="status" style={{ marginTop: 16 }}>
            {t("Changes saved.")}
          </p>
        )}

        <div className="form-grid" style={{ marginTop: 20 }}>
          <div className="field">
            <label className="label" htmlFor="pf-username">
              {t("Username")}
            </label>
            <input
              id="pf-username"
              className="input"
              value={value("username")}
              onChange={setField("username")}
              readOnly={!editing}
              autoComplete="username"
              maxLength={150}
            />
          </div>
          <div className="field">
            <label className="label" htmlFor="pf-fullname">
              {t("Full name")}
            </label>
            <input
              id="pf-fullname"
              className="input"
              value={value("full_name")}
              onChange={setField("full_name")}
              readOnly={!editing}
              placeholder={editing ? "Jane Doe" : t("Not provided")}
              autoComplete="name"
              maxLength={255}
            />
          </div>
          <div className="field">
            <label className="label" htmlFor="pf-email">
              {t("Email")}
            </label>
            <input id="pf-email" className="input" value={profile.email} readOnly />
            {editing && (
              <span className="field-hint">{t("Email is used for password recovery and cannot be edited here.")}</span>
            )}
          </div>
          <div className="field">
            <label className="label" htmlFor="pf-phone">
              {t("Phone number")}
            </label>
            <input
              id="pf-phone"
              className="input"
              type="tel"
              value={value("phone")}
              onChange={setField("phone")}
              readOnly={!editing}
              placeholder={editing ? "(555) 555-5555" : t("Not provided")}
              autoComplete="tel"
              maxLength={30}
            />
          </div>
          <div className="field">
            <label className="label" htmlFor="pf-grade">
              {t("School grade")}
            </label>
            <select
              id="pf-grade"
              className="input"
              value={editing ? form.grade_level : profile.grade_level ? String(profile.grade_level) : ""}
              onChange={setField("grade_level")}
              disabled={!editing}
            >
              <option value="">{t("Not a school student")}</option>
              {GRADE_OPTIONS.map((g) => (
                <option key={g} value={String(g)}>
                  {gradeLabel(t, g)}
                </option>
              ))}
            </select>
            <span className="field-hint">
              {t("Setting a grade turns on child mode: simpler answers for that age and safety checks.")}
            </span>
          </div>
          {(editing ? form.grade_level : profile.grade_level) && (
            <div className="field">
              <label className="label" htmlFor="pf-series">
                {t("Textbook series")}
              </label>
              <select
                id="pf-series"
                className="input"
                value={editing ? form.textbook_series : profile.textbook_series || ""}
                onChange={setField("textbook_series")}
                disabled={!editing}
              >
                <option value="">{t("Any series of my grade")}</option>
                {SCHOOL_SERIES.map(([code, name]) => (
                  <option key={code} value={code}>
                    {name}
                  </option>
                ))}
              </select>
              <span className="field-hint">{t("The textbooks your school uses. Answers will come from those books.")}</span>
            </div>
          )}
        </div>

        {error && (
          <p className="note note--err" role="alert" style={{ marginTop: 16 }}>
            {error}
          </p>
        )}

        {editing && (
          <div className="actions" style={{ marginTop: 20 }}>
            <button type="submit" className="btn btn--primary" disabled={saving}>
              {saving ? t("Saving…") : t("Save changes")}
            </button>
            <button type="button" className="btn" onClick={cancelEdit} disabled={saving}>
              {t("Cancel")}
            </button>
          </div>
        )}

        {joined && !editing && (
          <p className="field-hint" style={{ marginTop: 20 }}>
            {t("Joined")} {joined}
          </p>
        )}
      </form>
    </div>
  );
}
