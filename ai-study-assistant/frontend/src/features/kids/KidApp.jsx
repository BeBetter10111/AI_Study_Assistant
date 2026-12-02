import { useEffect, useMemo, useRef, useState } from "react";
import KidChat from "./KidChat";
import { BADGES, addStar, readStars } from "./stars";
import "./kids.css";

// Primary-school learners (profile grade 1–5) get this screen instead of the full app: four big picture buttons,
// Vietnamese only, no documents / exams / code practice. Grown-ups reach the full app behind a small sum.

const SUBJECT_EMOJI = {
  toan: "🔢",
  tieng_viet: "📝",
  tieng_anh: "🔤",
  tnxh: "🌳",
  khoa_hoc: "🔬",
  lich_su_dia_li: "🗺️",
  dao_duc: "💛",
  tin_hoc: "💻",
  cong_nghe: "🛠️",
  am_nhac: "🎵",
  mi_thuat: "🎨",
  giao_duc_the_chat: "⚽",
  hdtn: "🎒",
  khac: "📘",
};

const TILES = [
  { view: "ask", emoji: "💬", title: "Hỏi bài", sub: "Hỏi điều em muốn biết", tone: "blue" },
  { view: "homework", emoji: "✏️", title: "Làm bài tập", sub: "Mình gợi ý từng bước", tone: "orange" },
  { view: "books", emoji: "📚", title: "Sách của em", sub: "Hỏi về bài trong sách", tone: "green" },
  { view: "stars", emoji: "⭐", title: "Sao của em", sub: "Xem sao và huy hiệu", tone: "yellow" },
];

const TITLES = { ask: "Hỏi bài", homework: "Làm bài tập", books: "Sách của em", book: "Sách của em", stars: "Sao của em" };

const firstName = (profile) => {
  const full = (profile?.full_name || "").trim();
  if (full) return full.split(/\s+/).pop();
  return profile?.username || "bạn";
};

const bookTitle = (b) => b.filename.replace(/\.(pdf|docx|pptx|md)$/i, "").replace(/[_-]+/g, " ");

export default function KidApp({ profile, owner, library, onLogout, onOpenFullApp }) {
  const grade = profile.grade_level;
  const [view, setView] = useState("home");
  const [book, setBook] = useState(null);
  const [chatKey, setChatKey] = useState(0);
  const [stars, setStars] = useState(() => readStars(owner));
  const [grownUp, setGrownUp] = useState(false);

  useEffect(() => setStars(readStars(owner)), [owner]);

  const open = (next, selectedBook = null) => {
    setBook(selectedBook);
    setChatKey((k) => k + 1); // each visit starts a fresh conversation
    setView(next);
  };
  const goBack = () => setView(view === "book" ? "books" : "home");
  const earnStar = () => setStars(addStar(owner));

  return (
    <div className="kid">
      <header className="kid-top">
        {view === "home" ? (
          <div className="kid-hello">
            <span className="kid-avatar" aria-hidden="true">
              🧒
            </span>
            <span>
              Chào <b>{firstName(profile)}</b>! <small>Lớp {grade}</small>
            </span>
          </div>
        ) : (
          <button type="button" className="kid-back" onClick={goBack}>
            ⬅ Quay lại
          </button>
        )}
        {view !== "home" && <h1 className="kid-top-title">{view === "book" && book ? bookTitle(book) : TITLES[view]}</h1>}
        <div className="kid-top-right">
          <button type="button" className="kid-star-count" onClick={() => setView("stars")} title="Sao của em">
            ⭐ {stars}
          </button>
          <button
            type="button"
            className="kid-grownup"
            onClick={() => setGrownUp(true)}
            aria-label="Dành cho bố mẹ"
            title="Dành cho bố mẹ"
          >
            👨‍👩‍👧
          </button>
        </div>
      </header>

      <div className="kid-body">
        {view === "home" && (
          <div className="kid-home">
            <p className="kid-home-ask">Hôm nay em muốn làm gì?</p>
            <div className="kid-tiles">
              {TILES.map((t) => (
                <button
                  key={t.view}
                  type="button"
                  className={`kid-tile kid-tile--${t.tone}`}
                  onClick={() => (t.view === "stars" || t.view === "books" ? setView(t.view) : open(t.view))}
                >
                  <span className="kid-tile-emoji" aria-hidden="true">
                    {t.emoji}
                  </span>
                  <span className="kid-tile-title">{t.title}</span>
                  <span className="kid-tile-sub">{t.sub}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        {(view === "ask" || view === "homework") && (
          <KidChat key={chatKey} mode={view} grade={grade} onStar={earnStar} />
        )}
        {view === "book" && book && (
          <KidChat key={chatKey} mode="book" grade={grade} documentId={book.id} onStar={earnStar} />
        )}

        {view === "books" && <Bookshelf library={library} onPick={(b) => open("book", b)} />}
        {view === "stars" && <StarsPage stars={stars} onHomework={() => open("homework")} />}
      </div>

      {grownUp && (
        <GrownUpGate
          onClose={() => setGrownUp(false)}
          onLogout={onLogout}
          onOpenFullApp={() => {
            setGrownUp(false);
            onOpenFullApp();
          }}
        />
      )}
    </div>
  );
}

function Bookshelf({ library, onPick }) {
  const groups = useMemo(() => {
    const map = new Map();
    for (const b of library) {
      const key = b.subject || "khac";
      if (!map.has(key)) map.set(key, { name: b.subject_name || "Khác", books: [] });
      map.get(key).books.push(b);
    }
    return [...map.entries()];
  }, [library]);

  if (!library.length) {
    return (
      <div className="kid-empty">
        <div className="kid-hero-emoji" aria-hidden="true">
          📦
        </div>
        <p>Chưa có sách nào cho lớp của em.</p>
        <p className="kid-muted">Nhờ bố mẹ hoặc thầy cô thêm sách nhé!</p>
      </div>
    );
  }

  return (
    <div className="kid-shelf">
      {groups.map(([subject, group]) => (
        <section key={subject} className="kid-shelf-group">
          <h2 className="kid-shelf-title">
            <span aria-hidden="true">{SUBJECT_EMOJI[subject] || "📘"}</span> {group.name}
          </h2>
          <div className="kid-books">
            {group.books.map((b) => (
              <button key={b.id} type="button" className="kid-book" onClick={() => onPick(b)}>
                <span className="kid-book-cover" aria-hidden="true">
                  {SUBJECT_EMOJI[subject] || "📘"}
                </span>
                <span className="kid-book-name">{bookTitle(b)}</span>
              </button>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}

function StarsPage({ stars, onHomework }) {
  const next = BADGES.find((b) => b.stars > stars);
  return (
    <div className="kid-stars">
      <div className="kid-stars-big">
        <span aria-hidden="true">⭐</span>
        <b>{stars}</b>
        <span className="kid-muted">ngôi sao</span>
      </div>
      <p className="kid-stars-note">
        {next
          ? `Làm đúng thêm ${next.stars - stars} bài nữa để nhận huy hiệu “${next.name}” ${next.emoji}`
          : "Em đã nhận hết huy hiệu rồi. Giỏi quá! 🎉"}
      </p>
      <div className="kid-badges">
        {BADGES.map((b) => {
          const got = stars >= b.stars;
          return (
            <div key={b.stars} className={`kid-badge${got ? " is-got" : ""}`}>
              <span className="kid-badge-emoji" aria-hidden="true">
                {got ? b.emoji : "🔒"}
              </span>
              <span className="kid-badge-name">{b.name}</span>
              <span className="kid-muted">{b.stars} ⭐</span>
            </div>
          );
        })}
      </div>
      <button type="button" className="kid-btn kid-btn--big" onClick={onHomework}>
        ✏️ Làm bài tập để nhận sao
      </button>
    </div>
  );
}

// Grown-ups only: a sum a young child cannot do yet, then log out or open the full app (profile, grade, settings).
function GrownUpGate({ onClose, onLogout, onOpenFullApp }) {
  const [sum] = useState(() => ({ a: 12 + Math.floor(Math.random() * 8), b: 6 + Math.floor(Math.random() * 4) }));
  const [value, setValue] = useState("");
  const [passed, setPassed] = useState(false);
  const [wrong, setWrong] = useState(false);
  const inputRef = useRef(null);

  useEffect(() => {
    inputRef.current?.focus();
    const onKey = (e) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const check = (e) => {
    e.preventDefault();
    if (Number(value) === sum.a * sum.b) setPassed(true);
    else {
      setWrong(true);
      setValue("");
    }
  };

  return (
    <div className="kid-gate-scrim" onClick={onClose}>
      <div className="kid-gate" role="dialog" aria-modal="true" aria-labelledby="gate-title" onClick={(e) => e.stopPropagation()}>
        <h2 id="gate-title">👨‍👩‍👧 Dành cho bố mẹ</h2>
        {!passed ? (
          <form onSubmit={check}>
            <p>
              Để tiếp tục, hãy tính: <b>{sum.a} × {sum.b} = ?</b>
            </p>
            <input
              ref={inputRef}
              className="kid-gate-input"
              inputMode="numeric"
              value={value}
              onChange={(e) => {
                setValue(e.target.value.replace(/\D/g, ""));
                setWrong(false);
              }}
              aria-label="Kết quả"
            />
            {wrong && <p className="kid-gate-err">Chưa đúng, thử lại nhé.</p>}
            <div className="kid-gate-actions">
              <button type="button" className="kid-btn kid-btn--ghost" onClick={onClose}>
                Đóng
              </button>
              <button type="submit" className="kid-btn kid-btn--big" disabled={!value}>
                Tiếp tục
              </button>
            </div>
          </form>
        ) : (
          <div className="kid-gate-menu">
            <button type="button" className="kid-btn kid-btn--big" onClick={onOpenFullApp}>
              ⚙️ Mở giao diện đầy đủ (đổi lớp, cài đặt)
            </button>
            <button type="button" className="kid-btn kid-btn--danger" onClick={onLogout}>
              🚪 Đăng xuất
            </button>
            <details className="kid-gate-help">
              <summary>🔊 Nút “Nghe” không đọc tiếng Việt?</summary>
              <p>Máy cần có giọng đọc tiếng Việt. Cách nhanh nhất là mở trang này bằng Microsoft Edge (có sẵn giọng HoaiMy, NamMinh). Hoặc cài thêm:</p>
              <ul>
                <li>
                  <b>Windows:</b> Cài đặt → Thời gian và ngôn ngữ → Giọng nói → Thêm giọng nói → Tiếng Việt, rồi mở lại
                  trình duyệt.
                </li>
                <li>
                  <b>Android:</b> Cài đặt → Chuyển văn bản thành giọng nói → Công cụ của Google → tải dữ liệu tiếng Việt.
                </li>
                <li>
                  <b>iPad / iPhone:</b> Cài đặt → Trợ năng → Nội dung được đọc → Giọng nói → Tiếng Việt.
                </li>
              </ul>
            </details>
            <button type="button" className="kid-btn kid-btn--ghost" onClick={onClose}>
              Quay lại cho bé học
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
