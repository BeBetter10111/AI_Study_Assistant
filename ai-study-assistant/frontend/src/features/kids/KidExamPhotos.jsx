import { useEffect, useRef, useState } from "react";
import { getClassExamPhotoStatus, kidErrorMessage, submitClassExamPhotos } from "../../services/api";

const MAX_PHOTOS = 4;
const WAITING = ["reading", "review"];

// A class test done on paper: choose screen or paper, take 1–4 photos, then wait for the teacher to check them.
export default function KidExamPhotos({ exam, onScreen, onResult, onCancel }) {
  const [state, setState] = useState(null); // { status, result } of the latest paper
  const [photos, setPhotos] = useState([]); // [{ file, url }]
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const input = useRef(null);
  const urls = useRef([]);
  const waiting = WAITING.includes(state?.status);

  useEffect(() => {
    let alive = true;
    const load = () =>
      getClassExamPhotoStatus(exam.id)
        .then((res) => alive && setState(res.data))
        .catch((err) => alive && setError(kidErrorMessage(err, "Chưa xem được bài đã nộp.")));
    load();
    const timer = waiting ? setInterval(load, 15000) : null;
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [exam.id, waiting]);

  useEffect(() => () => urls.current.forEach((u) => URL.revokeObjectURL(u)), []);

  const add = (e) => {
    const chosen = Array.from(e.target.files || []);
    e.target.value = ""; // the same photo can be chosen again after removing it
    setError(photos.length + chosen.length > MAX_PHOTOS ? `Em chỉ nộp được ${MAX_PHOTOS} ảnh thôi nhé!` : null);
    const added = chosen.slice(0, MAX_PHOTOS - photos.length).map((file) => ({ file, url: URL.createObjectURL(file) }));
    urls.current.push(...added.map((p) => p.url));
    setPhotos([...photos, ...added]);
  };

  const send = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await submitClassExamPhotos(exam.id, photos.map((p) => p.file));
      setPhotos([]);
      setState(res.data);
    } catch (err) {
      setError(kidErrorMessage(err, "Chưa nộp được ảnh. Em thử lại nhé!"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="kid-ce">
      <div className="kid-ce-top">
        <span className="kid-ce-title">{exam.title}</span>
      </div>
      <div className="kid-drill-card kid-ce-card">
        {waiting && <p className="kid-bubble">📨 Em đã nộp ảnh bài làm. Đang chờ thầy cô xem bài nhé!</p>}
        {state?.status === "returned" && <p className="kid-bubble">📷 Ảnh chưa rõ. Em chụp lại bài giúp thầy cô nhé!</p>}
        {state?.result && (
          <button type="button" className="kid-btn kid-btn--big" onClick={() => onResult(state.result)}>
            🎉 Xem điểm bài làm trên giấy
          </button>
        )}
        {!exam.open && !state?.result && <p>Bài này đã đóng rồi em nhé.</p>}

        {exam.open && photos.length === 0 && (
          <button type="button" className="kid-btn kid-btn--big" onClick={onScreen}>
            📱 Làm trên máy
          </button>
        )}
        {exam.open && state && !waiting && (
          <>
            <input
              ref={input}
              type="file"
              accept="image/jpeg,image/png,image/webp"
              capture="environment"
              onChange={add}
              hidden
              data-testid="exam-photos"
            />
            {photos.length > 0 && (
              <>
                <p className="kid-muted">Ảnh có đủ cả trang và đọc rõ chữ không em?</p>
                <div className="kid-ce-photos">
                  {photos.map((p, i) => (
                    <figure key={p.url}>
                      <img src={p.url} alt={`Ảnh ${i + 1}`} />
                      <button
                        type="button"
                        className="kid-btn kid-btn--ghost kid-ce-small"
                        onClick={() => setPhotos(photos.filter((x) => x !== p))}
                        disabled={busy}
                      >
                        🗑 Bỏ ảnh {i + 1}
                      </button>
                    </figure>
                  ))}
                </div>
              </>
            )}
            {photos.length < MAX_PHOTOS && (
              <button type="button" className="kid-btn kid-btn--ghost" onClick={() => input.current?.click()} disabled={busy}>
                📷 {photos.length ? "Chụp thêm trang" : "Chụp bài làm trên giấy"}
              </button>
            )}
            {photos.length > 0 && (
              <button type="button" className="kid-btn kid-btn--big" onClick={send} disabled={busy}>
                {busy ? "Đang nộp…" : `📨 Nộp ${photos.length} ảnh`}
              </button>
            )}
          </>
        )}
      </div>
      {error && <p className="kid-error" role="alert">{error}</p>}
      <div className="kid-ce-nav">
        <button type="button" className="kid-btn kid-btn--ghost" onClick={onCancel} disabled={busy}>
          ⬅ Quay lại
        </button>
      </div>
    </div>
  );
}
