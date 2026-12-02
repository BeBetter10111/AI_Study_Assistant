import { useState } from "react";
import { api, registerUser } from "../../services/api";
import { authStyles as styles } from "./authStyles";
import { GRADES, SCHOOL_SERIES } from "../../utils/library";

// Grade 1–5 opens the kids screen after login; 6–12 keeps the full app with child-safe answers.
const gradeLabel = (g) =>
  g <= 5 ? `Grade ${g} (primary school)` : g <= 9 ? `Grade ${g} (lower secondary)` : `Grade ${g} (upper secondary)`;

const extractErrorMessage = (err) => {
  if (!err.response) {
    // No response means the request did not reach the backend or was blocked by CORS.
    // Show the requested URL and the page origin to make the problem clear.
    const target = api.defaults.baseURL || "(VITE_API_BASE_URL is not configured)";
    return (
      `Could not connect to the server (Network Error) at ${target}. ` +
      `Please verify that the backend is running and ALLOWED_ORIGINS permits ${window.location.origin}.`
    );
  }
  const detail = err.response.data?.detail;
  if (typeof detail === "string") {
    return detail;
  }
  if (Array.isArray(detail)) {
    return detail.map((d) => d.msg || JSON.stringify(d)).join("; ");
  }
  if (detail && typeof detail === "object") {
    return JSON.stringify(detail);
  }
  return err.message || "Sign up failed. Please try again.";
};

export default function SignupPage({ onGoLogin }) {
  const [form, setForm] = useState({
    username: "",
    fullName: "",
    email: "",
    phone: "",
    password: "",
    confirmPassword: "",
    grade: "",
    series: "",
  });
  const [error, setError] = useState(null);
  const [isLoading, setIsLoading] = useState(false);

  const handleChange = (field) => (e) =>
    setForm((prev) => ({ ...prev, [field]: e.target.value }));

  const handleSignup = async (e) => {
    e.preventDefault();
    setError(null);

    if (!form.username.trim() || !form.email.trim() || !form.password) {
      setError("Please fill in all required fields.");
      return;
    }
    if (form.password !== form.confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    if (form.password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }

    setIsLoading(true);
    try {
      await registerUser({
        username: form.username.trim(),
        full_name: form.fullName.trim() || null,
        email: form.email.trim(),
        phone: form.phone.trim() || null,
        password: form.password,
        grade_level: form.grade ? Number(form.grade) : null,
        textbook_series: form.grade && form.series ? form.series : null,
      });
      onGoLogin("Sign up succeed! Please login.", form.email.trim());
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div style={styles.page}>
      <h1 style={styles.appTitle}>AI Study Assistant</h1>

      <div style={styles.card}>
        <h2 style={styles.cardTitle}>Sign up for a new account</h2>
        <p style={styles.cardSubtitle}>Enter your information below to sign up</p>

        <form onSubmit={handleSignup} style={styles.form}>
          <div style={styles.fieldGroup}>
            <label style={styles.label}>Username</label>
            <input
              style={styles.input}
              type="text"
              value={form.username}
              onChange={handleChange("username")}
              disabled={isLoading}
            />
          </div>

          <div style={styles.fieldGroup}>
            <label style={styles.label}>Full Name</label>
            <input
              style={styles.input}
              type="text"
              value={form.fullName}
              onChange={handleChange("fullName")}
              disabled={isLoading}
            />
          </div>

          <div style={styles.fieldGroup}>
            <label style={styles.label}>Email</label>
            <input
              style={styles.input}
              type="email"
              value={form.email}
              onChange={handleChange("email")}
              autoComplete="email"
              disabled={isLoading}
            />
          </div>

          <div style={styles.fieldGroup}>
            <label style={styles.label}>Phone Number</label>
            <input
              style={styles.input}
              type="tel"
              value={form.phone}
              onChange={handleChange("phone")}
              disabled={isLoading}
            />
          </div>

          <div style={styles.fieldGroup}>
            <label style={styles.label}>Password</label>
            <input
              style={styles.input}
              type="password"
              value={form.password}
              onChange={handleChange("password")}
              autoComplete="new-password"
              disabled={isLoading}
            />
          </div>

          <div style={styles.fieldGroup}>
            <label style={styles.label}>Confirm Password</label>
            <input
              style={styles.input}
              type="password"
              value={form.confirmPassword}
              onChange={handleChange("confirmPassword")}
              autoComplete="new-password"
              disabled={isLoading}
            />
          </div>

          <div style={styles.fieldGroup}>
            <label style={styles.label} htmlFor="su-grade">
              Who will use this account?
            </label>
            <select
              id="su-grade"
              style={styles.select}
              value={form.grade}
              onChange={handleChange("grade")}
              disabled={isLoading}
            >
              <option value="">Adult / university student</option>
              {GRADES.map((g) => (
                <option key={g} value={g}>
                  {gradeLabel(g)}
                </option>
              ))}
            </select>
            {form.grade && Number(form.grade) <= 5 && (
              <p style={styles.hint}>
                A primary-school child gets a simple screen in Vietnamese with big buttons, voice input and step-by-step
                hints. Tip for parents: choose “Adult” here, then add your child on the Family page. Your child signs
                in with a picture and a 4-digit PIN, and you get reports, a daily time limit and safety alerts.
              </p>
            )}
          </div>

          {form.grade && (
            <div style={styles.fieldGroup}>
              <label style={styles.label} htmlFor="su-series">
                Textbook series at school
              </label>
              <select
                id="su-series"
                style={styles.select}
                value={form.series}
                onChange={handleChange("series")}
                disabled={isLoading}
              >
                <option value="">Not sure / any series</option>
                {SCHOOL_SERIES.map(([code, name]) => (
                  <option key={code} value={code}>
                    {name}
                  </option>
                ))}
              </select>
            </div>
          )}

          {error && <p style={styles.error}>{error}</p>}

          <button type="submit" style={styles.submitButton} disabled={isLoading}>
            {isLoading ? "Creating account…" : "Sign up"}
          </button>
        </form>

        <p style={styles.switchText}>
          Already have an account?{" "}
          <button type="button" style={styles.switchLink} onClick={() => onGoLogin()}>
            Login
          </button>
        </p>
      </div>
    </div>
  );
}
