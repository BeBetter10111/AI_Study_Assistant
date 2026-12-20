import { useEffect, useRef, useState } from "react";
import { childLogin, getDeviceProfiles, kidErrorMessage, getFamilyDevice, setFamilyDevice } from "../../services/api";
import KidPinEntry from "./KidPinEntry";
import KidScenery from "./KidScenery";
import "./kids.css";

// Sign-in screen of a family device: "Ai đang học?" — the child taps their avatar and types a 4-digit PIN.
// A grown-up can still use the normal login below it.
export default function KidPicker({ onChildSignedIn, onAdultLogin }) {
  const [state, setState] = useState({ loading: true, parentName: "", children: [] });
  const [picked, setPicked] = useState(null);
  const [pin, setPin] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  // The parent re-creates this callback on every render; load the profiles once, not on each of those.
  const adultLoginRef = useRef(onAdultLogin);
  adultLoginRef.current = onAdultLogin;

  useEffect(() => {
    const onAdultLogin = () => adultLoginRef.current();
    const token = getFamilyDevice();
    if (!token) {
      onAdultLogin();
      return;
    }
    getDeviceProfiles(token)
      .then((res) => setState({ loading: false, parentName: res.data.parent_name, children: res.data.children }))
      .catch((err) => {
        if (err?.response?.status === 401) {
          setFamilyDevice(null); // the parent changed their password or the device token expired
          onAdultLogin();
        } else {
          setState((s) => ({ ...s, loading: false }));
          setError("Chưa kết nối được. Bé thử lại sau nhé!");
        }
      });
  }, []);

  const submit = async (code) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await childLogin(getFamilyDevice(), picked.id, code);
      localStorage.setItem("auth_token", res.data.access_token);
      localStorage.setItem("auth_email", `child:${picked.id}`);
      onChildSignedIn(`child:${picked.id}`, res.data.access_token);
    } catch (err) {
      setPin("");
      setError(kidErrorMessage(err, "Mã PIN chưa đúng rồi. Bé thử lại nhé!"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="kid">
      <KidScenery />
      <div className="kid-body">
        <div className="kid-picker">
          {!picked ? (
            <>
              <div className="kid-hero-emoji" aria-hidden="true">
                👋
              </div>
              <h1 className="kid-hero-title">Ai đang học đó?</h1>
              {state.parentName && <p className="kid-hero-sub">Gia đình của {state.parentName}</p>}
              {state.loading && <p className="kid-muted">Đang tải…</p>}
              <div className="kid-picker-grid">
                {state.children.map((c, i) => (
                  <button
                    key={c.id}
                    type="button"
                    className="kid-profile"
                    style={{ "--i": i }}
                    onClick={() => {
                      setPicked(c);
                      setPin("");
                      setError(null);
                    }}
                  >
                    <span className="kid-profile-avatar" aria-hidden="true">
                      {c.avatar || "🧒"}
                    </span>
                    <span className="kid-profile-name">{c.name}</span>
                  </button>
                ))}
              </div>
              {!state.loading && !state.children.length && (
                <p className="kid-muted">Chưa có hồ sơ của bé nào. Bố mẹ đăng nhập để thêm nhé.</p>
              )}
            </>
          ) : (
            <KidPinEntry profile={picked} pin={pin} setPin={setPin} busy={busy} onComplete={submit}
              onBack={() => setPicked(null)} />
          )}
          {error && (
            <p className="kid-error kid-picker-error" role="alert">
              {error}
            </p>
          )}
          <button type="button" className="kid-adult-link" onClick={onAdultLogin}>
            👨‍👩‍👧 Bố mẹ đăng nhập
          </button>
        </div>
      </div>
    </div>
  );
}
