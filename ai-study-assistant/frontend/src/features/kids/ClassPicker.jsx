import { useEffect, useState } from "react";
import { classLogin, classProfiles, getClassCode, kidErrorMessage, setClassCode } from "../../services/api";
import KidPinEntry from "./KidPinEntry";
import KidScenery from "./KidScenery";
import "./kids.css";

// Sign-in of a school class: the device remembers the class code (typed once by the teacher), each pupil taps
// their avatar and types their 4-digit PIN.
export default function ClassPicker({ onSignedIn, onAdultLogin }) {
  const [code, setCode] = useState(() => getClassCode() || "");
  const [typed, setTyped] = useState("");
  const [cls, setCls] = useState(null); // {class_name, class_code, students}
  const [loading, setLoading] = useState(Boolean(getClassCode()));
  const [picked, setPicked] = useState(null);
  const [pin, setPin] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!code) return;
    setLoading(true);
    setError(null);
    classProfiles(code)
      .then((res) => {
        setCls(res.data);
        setClassCode(res.data.class_code);
      })
      .catch((err) => {
        if (err?.response?.status === 404) {
          setClassCode(null);
          setCode("");
        }
        setError(kidErrorMessage(err, "Chưa tải được lớp. Em thử lại sau nhé!"));
      })
      .finally(() => setLoading(false));
  }, [code]);

  const submit = async (value) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await classLogin(cls.class_code, picked.id, value);
      const who = `pupil:${picked.id}`;
      localStorage.setItem("auth_token", res.data.access_token);
      localStorage.setItem("auth_email", who);
      onSignedIn(who, res.data.access_token);
    } catch (err) {
      setPin("");
      setError(kidErrorMessage(err, "Mã PIN chưa đúng rồi. Em thử lại nhé!"));
    } finally {
      setBusy(false);
    }
  };

  const forgetClass = () => {
    setClassCode(null);
    setCls(null);
    setCode("");
    setPicked(null);
  };

  return (
    <div className="kid">
      <KidScenery />
      <div className="kid-body">
        <div className="kid-picker">
          {!cls ? (
            <form
              className="kid-class-code"
              onSubmit={(e) => {
                e.preventDefault();
                if (typed.trim()) setCode(typed.trim().toUpperCase());
              }}
            >
              <div className="kid-hero-emoji" aria-hidden="true">
                🏫
              </div>
              <h1 className="kid-hero-title">Mã lớp của em là gì?</h1>
              <p className="kid-hero-sub">Thầy cô nhập mã lớp một lần cho máy này.</p>
              <input
                className="kid-class-input"
                value={typed}
                onChange={(e) => setTyped(e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 8))}
                placeholder="VD: K7M2QX"
                aria-label="Mã lớp"
                autoFocus
              />
              <button type="submit" className="kid-btn kid-btn--big" disabled={!typed.trim() || loading}>
                {loading ? "Đang tìm lớp…" : "Vào lớp"}
              </button>
            </form>
          ) : !picked ? (
            <>
              <div className="kid-hero-emoji" aria-hidden="true">
                👋
              </div>
              <h1 className="kid-hero-title">Ai đang học đó?</h1>
              <p className="kid-hero-sub">Lớp {cls.class_name}</p>
              <div className="kid-picker-grid">
                {cls.students.map((s, i) => (
                  <button
                    key={s.id}
                    type="button"
                    className="kid-profile"
                    style={{ "--i": i }}
                    onClick={() => {
                      setPicked(s);
                      setPin("");
                      setError(null);
                    }}
                  >
                    <span className="kid-profile-avatar" aria-hidden="true">
                      {s.avatar || "🧒"}
                    </span>
                    <span className="kid-profile-name">{s.name}</span>
                  </button>
                ))}
              </div>
              {!cls.students.length && <p className="kid-muted">Lớp chưa có học sinh nào.</p>}
            </>
          ) : (
            <KidPinEntry
              profile={picked}
              pin={pin}
              setPin={setPin}
              busy={busy}
              onComplete={submit}
              onBack={() => setPicked(null)}
              hint="Em nhập mã bí mật 4 số nhé"
            />
          )}
          {error && (
            <p className="kid-error kid-picker-error" role="alert">
              {error}
            </p>
          )}
          {cls && !picked && (
            <button type="button" className="kid-adult-link" onClick={forgetClass}>
              🔁 Đổi lớp khác
            </button>
          )}
          <button type="button" className="kid-adult-link" onClick={onAdultLogin}>
            👩‍🏫 Thầy cô / bố mẹ đăng nhập
          </button>
        </div>
      </div>
    </div>
  );
}
