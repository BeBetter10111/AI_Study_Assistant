import { useEffect } from "react";

// The 4-digit PIN pad shown after a child picks their avatar (family device and school class sign-in).
// The keyboard works too: digits, Backspace, Escape (back to the avatars).
export default function KidPinEntry({ profile, pin, setPin, busy, onComplete, onBack, hint = "Bé nhập mã bí mật 4 số nhé" }) {
  const press = (digit) => {
    if (busy || pin.length >= 4) return;
    const next = pin + digit;
    setPin(next);
    if (next.length === 4) onComplete(next);
  };

  useEffect(() => {
    const onKey = (e) => {
      if (/^\d$/.test(e.key)) press(e.key);
      else if (e.key === "Backspace") setPin((p) => p.slice(0, -1));
      else if (e.key === "Escape") onBack();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  });

  return (
    <>
      <div className="kid-profile-avatar kid-profile-avatar--big" aria-hidden="true">
        {profile.avatar || "🧒"}
      </div>
      <h1 className="kid-hero-title">Chào {profile.name}!</h1>
      <p className="kid-hero-sub">{hint}</p>
      <div className="kid-pin-dots" aria-label={`Đã nhập ${pin.length} trên 4 số`}>
        {[0, 1, 2, 3].map((i) => (
          <span key={i} className={i < pin.length ? "is-on" : ""} />
        ))}
      </div>
      <div className="kid-pinpad">
        {["1", "2", "3", "4", "5", "6", "7", "8", "9"].map((d) => (
          <button key={d} type="button" className="kid-pin-key" onClick={() => press(d)} disabled={busy}>
            {d}
          </button>
        ))}
        <button type="button" className="kid-pin-key kid-pin-key--soft" onClick={onBack}>
          ⬅
        </button>
        <button type="button" className="kid-pin-key" onClick={() => press("0")} disabled={busy}>
          0
        </button>
        <button
          type="button"
          className="kid-pin-key kid-pin-key--soft"
          onClick={() => setPin((p) => p.slice(0, -1))}
          aria-label="Xóa một số"
        >
          ⌫
        </button>
      </div>
    </>
  );
}
