import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import KidChat from "./KidChat";
import KidDrill from "./KidDrill";
import KidClassExam from "./KidClassExam";
import KidEnglish from "./KidEnglish";
import KidReading from "./KidReading";
import KidWriting from "./KidWriting";
import KidTvPractice from "./KidTvPractice";
import KidReview from "./KidReview";
import KidScenery, { KidMascot } from "./KidScenery";
import ListenButton from "./ListenButton";
import { speakLabel, speakVietnamese } from "./speech";
import { BADGES } from "./stars";
import { celebrate } from "../practice/celebrate";
import { kidErrorMessage, getKidRewards, getKidStatus, getTodayCards, kidHeartbeat, parentUnlock } from "../../services/api";
import "./kids.css";

// Primary-school learners (profile grade 1–5) get this screen instead of the full app: four big picture buttons,
// Vietnamese only, no documents / exams / code practice.
// * Child account (made by a parent on the Family page): time on screen is counted, a daily limit ends the
//   session, and the grown-up button asks for the PARENT's password.
// * Self-registered pupil (older accounts): the grown-up button asks a small sum instead.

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

// Lớp 1 (most cannot read yet in the first term) gets fewer, bigger tiles without the small print, in the order of
// what the year is about: học vần first, then chính tả and đọc, then sums. Each tile says its name when tapped, and
// every exercise behind them reads its questions aloud (`readAloud`). "Hỏi bài" is there too, voice first: a big
// micro button and the answer read aloud. "Làm bài tập" and "Sách của em" need typing or reading, so they are left
// out; the stars stay one tap away in the top bar.
const GRADE1_VIEWS = ["phonics", "math", "english", "spelling", "reading", "ask", "drill", "review"];

const EXAM_TILE = { view: "exams", emoji: "📝", title: "Bài kiểm tra", sub: "Bài thầy cô giao cho lớp", tone: "yellow" };

const TILES = [
  { view: "math", emoji: "🔢", title: "Toán", sub: "Đếm, so sánh, hình, xem giờ", tone: "green", maxGrade: 1 },
  { view: "english", emoji: "🌍", title: "Tiếng Anh", sub: "Nghe từ, nhìn hình, nhớ nghĩa", tone: "orange" },
  { view: "phonics", emoji: "🔡", title: "Học vần", sub: "Âm, vần, dấu thanh, ghép tiếng", tone: "pink", maxGrade: 1 },
  { view: "ask", emoji: "💬", title: "Hỏi bài", sub: "Hỏi điều em muốn biết", tone: "blue" },
  { view: "homework", emoji: "✏️", title: "Làm bài tập", sub: "Mình gợi ý từng bước", tone: "orange" },
  { view: "books", emoji: "📚", title: "Sách của em", sub: "Hỏi về bài trong sách", tone: "green" },
  { view: "stars", emoji: "⭐", title: "Sao của em", sub: "Xem sao và huy hiệu", tone: "yellow" },
  { view: "review", emoji: "🃏", title: "Thẻ ghi nhớ", sub: "Ôn lại mỗi ngày một chút", tone: "purple" },
  { view: "drill", emoji: "⚡", title: "Nhẩm nhanh", sub: "Thi tính nhanh 1 phút", tone: "pink" },
  { view: "spelling", emoji: "🔤", title: "Chính tả", sub: "Tiếng Việt: viết đúng từng chữ", tone: "blue" },
  { view: "words", emoji: "📖", title: "Từ và câu", sub: "Tiếng Việt: từ loại, kiểu câu, dấu câu", tone: "green", minGrade: 2 },
  { view: "reading", emoji: "📚", title: "Đọc hiểu", sub: "Tiếng Việt: đọc bài, trả lời câu hỏi", tone: "orange" },
  { view: "writing", emoji: "✍️", title: "Viết đoạn văn", sub: "Tiếng Việt: em tự viết, cô nhận xét", tone: "purple", minGrade: 2 },
];

// A pupil of a school class (signed in with the class code) also sees the tests the teacher published, first.
const tilesFor = (grade, inClass = false) => [
  ...(inClass ? [EXAM_TILE] : []),
  ...(grade === 1
    ? GRADE1_VIEWS.map((v) => TILES.find((t) => t.view === v))
    : TILES.filter((t) => (!t.minGrade || grade >= t.minGrade) && (!t.maxGrade || grade <= t.maxGrade))),
];

const HOME_ASK = "Hôm nay em muốn làm gì nào? ✨";
const HOME_ASK_GRADE1 = "Hôm nay em muốn học gì nào? Em chạm vào một ô nhé! ✨";

const BOOK_TONES = ["green", "blue", "orange", "pink", "purple"];

const TITLES = {
  ask: "Hỏi bài",
  homework: "Làm bài tập",
  books: "Sách của em",
  book: "Sách của em",
  stars: "Sao của em",
  review: "Thẻ ghi nhớ",
  drill: "Nhẩm nhanh",
  phonics: "Học vần",
  math: "Toán",
  english: "Tiếng Anh",
  spelling: "Chính tả",
  words: "Luyện từ và câu",
  reading: "Đọc hiểu",
  writing: "Viết đoạn văn",
  exams: "Bài kiểm tra",
};
const DIRECT_VIEWS = new Set(["exams", "stars", "books", "review", "drill", "english", "math", "phonics", "spelling", "words", "reading", "writing"]); // no fresh conversation needed

const firstName = (profile) => {
  const full = (profile?.full_name || "").trim();
  if (full) return full.split(/\s+/).pop();
  return profile?.username || "bạn";
};

const bookTitle = (b) => b.filename.replace(/\.(pdf|docx|pptx|md)$/i, "").replace(/[_-]+/g, " ");

export default function KidApp({ profile, library, onLogout, onOpenFullApp, onSwitchToParent, onSwitchChild }) {
  const grade = profile.grade_level;
  const firstGrade = grade === 1;
  const isChild = Boolean(profile.is_child);
  const [view, setView] = useState("home");
  const [book, setBook] = useState(null);
  const [chatKey, setChatKey] = useState(0);
  const [stars, setStars] = useState(profile.kid_stars || 0);
  const [grownUp, setGrownUp] = useState(false);
  const [time, setTime] = useState(null); // {used_min, limit_min, remaining_min, time_up} for child accounts

  useEffect(() => setStars(profile.kid_stars || 0), [profile.kid_stars]);

  // Time on screen: one heartbeat a minute while the page is visible; the server enforces the parent's limit.
  const beat = useCallback(() => {
    if (document.visibilityState !== "visible") return;
    kidHeartbeat()
      .then((res) => setTime(res.data))
      .catch(() => {
        /* offline for a moment: the next beat retries */
      });
  }, []);
  useEffect(() => {
    if (!isChild) return undefined;
    getKidStatus()
      .then((res) => setTime(res.data))
      .catch(() => {});
    beat();
    const timer = setInterval(beat, 60000);
    document.addEventListener("visibilitychange", beat);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", beat);
    };
  }, [isChild, beat]);
  const timeUp = Boolean(time?.time_up);

  // Cards due today, shown on the "Thẻ ghi nhớ" tile; refreshed each time the learner is back on the home screen.
  const [dueCards, setDueCards] = useState(0);
  useEffect(() => {
    if (view !== "home") return;
    getTodayCards()
      .then(({ data }) => setDueCards(data.due_total))
      .catch(() => setDueCards(0));
  }, [view]);

  // Achievements (right answers in a row, days in a row): checked on the home screen and the stars page. The server
  // records a newly reached one and its bonus stars; it comes back once in `new`, to celebrate.
  const [rewards, setRewards] = useState(null);
  const [celebrating, setCelebrating] = useState([]);
  const closeReward = useCallback(() => setCelebrating([]), []);
  useEffect(() => {
    if (view !== "home" && view !== "stars") return;
    getKidRewards()
      .then(({ data }) => {
        setRewards(data);
        setStars(data.stars); // every star is counted on the server, bonus stars included
        if (data.new?.length) {
          setCelebrating(data.new);
          celebrate(true);
        }
      })
      .catch(() => {});
  }, [view]);

  const open = (next, selectedBook = null) => {
    setBook(selectedBook);
    setChatKey((k) => k + 1); // each visit starts a fresh conversation
    setView(next);
  };
  const goBack = () => setView(view === "book" ? "books" : "home");
  const earnStar = () => setStars((n) => n + 1); // the server counts the star too (family report)
  const onTimeUp = () => setTime((t) => ({ ...(t || {}), time_up: true, remaining_min: 0 }));

  return (
    <div className="kid">
      <KidScenery />
      <header className="kid-top">
        {view === "home" ? (
          <div className="kid-hello">
            <span className="kid-avatar" aria-hidden="true">
              {profile.avatar || "🧒"}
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
          {time?.limit_min && !timeUp && (
            <span className={`kid-clock${time.remaining_min <= 5 ? " is-low" : ""}`} title="Thời gian học còn lại hôm nay">
              ⏰ còn {time.remaining_min} phút
            </span>
          )}
          {rewards?.streak > 0 && (
            <button
              type="button"
              className="kid-streak-chip"
              onClick={() => setView("stars")}
              title={`Em đã học ${rewards.streak} ngày liên tiếp`}
              aria-label={`${rewards.streak} ngày học liên tiếp`}
            >
              🔥 {rewards.streak}
            </button>
          )}
          <button type="button" className="kid-star-count" onClick={() => setView("stars")} title="Sao của em">
            <span className="kid-star-icon" key={stars} aria-hidden="true">
              ⭐
            </span>{" "}
            {stars}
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
        {timeUp && <TimeUp onSwitchChild={isChild ? onSwitchChild : null} />}
        {!timeUp && view === "home" && (
          <div className="kid-home">
            <div className="kid-greet">
              <KidMascot size="lg" />
              <p className="kid-bubble kid-home-ask">{firstGrade ? HOME_ASK_GRADE1 : HOME_ASK}</p>
              {firstGrade && <ListenButton text={HOME_ASK_GRADE1} label="Nghe" />}
            </div>
            <div className={`kid-tiles${firstGrade ? " kid-tiles--big" : ""}`}>
              {tilesFor(grade, Boolean(profile.school_class_id)).map((t, i, list) => (
                <button
                  key={t.view}
                  type="button"
                  className={`kid-tile kid-tile--${t.tone}${t.wide || (list.length % 2 && i === list.length - 1) ? " kid-tile--wide" : ""}`}
                  style={{ "--i": i }}
                  onClick={() => {
                    if (firstGrade) speakLabel(t.title); // a child who cannot read hears where they are going
                    if (DIRECT_VIEWS.has(t.view)) setView(t.view);
                    else open(t.view);
                  }}
                >
                  {t.view === "review" && dueCards > 0 && (
                    <span className="kid-tile-badge" aria-label={`${dueCards} thẻ cần ôn hôm nay`}>
                      {dueCards}
                    </span>
                  )}
                  <span className="kid-tile-emoji" aria-hidden="true">
                    {t.emoji}
                  </span>
                  <span className="kid-tile-title">{t.title}</span>
                  {!firstGrade && <span className="kid-tile-sub">{t.sub}</span>}
                </button>
              ))}
            </div>
          </div>
        )}

        {!timeUp && (view === "ask" || view === "homework") && (
          <KidChat key={chatKey} mode={view} grade={grade} onStar={earnStar} onTimeUp={onTimeUp} readAloud={firstGrade} />
        )}
        {!timeUp && view === "book" && book && (
          <KidChat key={chatKey} mode="book" grade={grade} documentId={book.id} onStar={earnStar} onTimeUp={onTimeUp} />
        )}

        {!timeUp && view === "books" && <Bookshelf library={library} onPick={(b) => open("book", b)} />}
        {!timeUp && view === "stars" && <StarsPage stars={stars} rewards={rewards} onPractice={() => setView("home")} />}
        {!timeUp && view === "review" && <KidReview grade={grade} onStar={earnStar} />}
        {!timeUp && view === "drill" && <KidDrill onStar={earnStar} />}
        {!timeUp && ["math", "phonics", "spelling", "words"].includes(view) && (
          <KidTvPractice key={view} bank={view} onStar={earnStar} readAloud={firstGrade} />
        )}
        {!timeUp && view === "english" && <KidEnglish onStar={earnStar} readAloud={firstGrade} />}
        {!timeUp && view === "exams" && <KidClassExam onStar={earnStar} readAloud={firstGrade} />}
        {!timeUp && view === "reading" && <KidReading onStar={earnStar} />}
        {!timeUp && view === "writing" && <KidWriting onStar={earnStar} />}
      </div>

      {celebrating.length > 0 && (
        <RewardPopup items={celebrating} readAloud={firstGrade} onClose={closeReward} />
      )}

      {grownUp &&
        (isChild ? (
          <ParentGate
            onClose={() => setGrownUp(false)}
            onUnlocked={(token) => {
              setGrownUp(false);
              onSwitchToParent(token);
            }}
            onSwitchChild={onSwitchChild}
          />
        ) : (
          <GrownUpGate
            onClose={() => setGrownUp(false)}
            onLogout={onLogout}
            allowFullApp={!profile.school_class_id}
            onOpenFullApp={() => {
              setGrownUp(false);
              onOpenFullApp();
            }}
          />
        ))}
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
            {group.books.map((b, i) => (
              <button
                key={b.id}
                type="button"
                className={`kid-book kid-book--${BOOK_TONES[i % BOOK_TONES.length]}`}
                style={{ "--i": i }}
                onClick={() => onPick(b)}
              >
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

function StarsPage({ stars, rewards, onPractice }) {
  const next = BADGES.find((b) => b.stars > stars);
  const list = rewards?.achievements || [];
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
            <div key={b.stars} className={`kid-badge${got ? " is-got" : ""}`} style={{ "--i": BADGES.indexOf(b) }}>
              <span className="kid-badge-emoji" aria-hidden="true">
                {got ? b.emoji : "🔒"}
              </span>
              <span className="kid-badge-name">{b.name}</span>
              <span className="kid-muted">{b.stars} ⭐</span>
            </div>
          );
        })}
      </div>

      {rewards && (
        <>
          <AchievementGroup
            title="🔥 Chuỗi ngày học"
            value={rewards.streak}
            valueLabel={`${rewards.streak} ngày liên tiếp`}
            items={list.filter((a) => a.kind === "streak")}
            nextText={(a, left) => `Học thêm ${left} ngày nữa để nhận “${a.name}” ${a.emoji} (+${a.bonus} ⭐)`}
            unit="ngày"
          />
          <AchievementGroup
            title="🎯 Làm đúng liên tiếp"
            value={rewards.best_combo}
            valueLabel={`Đang đúng liền ${rewards.current_combo} bài · Kỉ lục ${rewards.best_combo} bài`}
            items={list.filter((a) => a.kind === "combo")}
            nextText={(a) => `Làm đúng liền ${a.goal} bài để nhận “${a.name}” ${a.emoji} (+${a.bonus} ⭐)`}
            unit="bài"
          />
        </>
      )}

      <button type="button" className="kid-btn kid-btn--big" onClick={onPractice}>
        ✏️ Làm bài để nhận sao
      </button>
    </div>
  );
}

function AchievementGroup({ title, value, valueLabel, items, nextText, unit }) {
  const next = items.find((a) => !a.earned);
  return (
    <section className="kid-achieve">
      <h2 className="kid-achieve-title">{title}</h2>
      <p className="kid-achieve-value">{valueLabel}</p>
      {next && <p className="kid-stars-note">{nextText(next, next.goal - value)}</p>}
      <div className="kid-badges">
        {items.map((a, i) => (
          <div key={a.code} className={`kid-badge${a.earned ? " is-got" : ""}`} style={{ "--i": i }}>
            <span className="kid-badge-emoji" aria-hidden="true">
              {a.earned ? a.emoji : "🔒"}
            </span>
            <span className="kid-badge-name">{a.name}</span>
            <span className="kid-muted">
              {a.goal} {unit} · +{a.bonus} ⭐
            </span>
          </div>
        ))}
      </div>
    </section>
  );
}

// Shown once when the server reports newly earned achievements; read aloud for children who cannot read yet.
function RewardPopup({ items, readAloud, onClose }) {
  const bonus = items.reduce((sum, a) => sum + a.bonus, 0);
  const text = `Chúc mừng em! Em nhận huy hiệu ${items.map((a) => a.name).join(", ")} và được thêm ${bonus} ngôi sao!`;
  useEffect(() => {
    if (readAloud) speakVietnamese(text);
    const onKey = (e) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [readAloud, text, onClose]);
  return (
    <div className="kid-gate-scrim" onClick={onClose}>
      <div className="kid-gate kid-reward" role="dialog" aria-modal="true" aria-labelledby="reward-title" onClick={(e) => e.stopPropagation()}>
        <div className="kid-reward-emojis" aria-hidden="true">
          {items.map((a) => (
            <span key={a.code}>{a.emoji}</span>
          ))}
        </div>
        <h2 id="reward-title">Chúc mừng em! 🎉</h2>
        {items.map((a) => (
          <p key={a.code} className="kid-reward-line">
            Huy hiệu <b>“{a.name}”</b>
          </p>
        ))}
        <p className="kid-reward-bonus">+{bonus} ⭐</p>
        <div className="kid-gate-actions">
          {readAloud && <ListenButton text={text} label="Nghe" />}
          <button type="button" className="kid-btn kid-btn--big" onClick={onClose}>
            Tuyệt quá!
          </button>
        </div>
      </div>
    </div>
  );
}

function TimeUp({ onSwitchChild }) {
  return (
    <div className="kid-empty kid-timeup">
      <div className="kid-hero-emoji kid-sleepy" aria-hidden="true">
        🦉<span className="kid-zzz">z z z</span>
      </div>
      <h1 className="kid-hero-title">Hôm nay mình học đủ rồi!</h1>
      <p className="kid-hero-sub">Bạn giỏi lắm! Nghỉ ngơi, chơi với gia đình nhé. Ngày mai mình lại cùng học tiếp nha. 👋</p>
      {onSwitchChild && (
        <button type="button" className="kid-btn kid-btn--ghost" onClick={onSwitchChild}>
          🔁 Đổi bạn khác
        </button>
      )}
    </div>
  );
}

// Child account: back to the parent account needs the PARENT's password; switching child needs nothing.
function ParentGate({ onClose, onUnlocked, onSwitchChild }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const inputRef = useRef(null);

  useEffect(() => {
    inputRef.current?.focus();
    const onKey = (e) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const submit = async (e) => {
    e.preventDefault();
    if (!password || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await parentUnlock(password);
      onUnlocked(res.data.access_token);
    } catch (err) {
      setPassword("");
      setError(kidErrorMessage(err, "Mật khẩu của bố mẹ chưa đúng."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="kid-gate-scrim" onClick={onClose}>
      <div className="kid-gate" role="dialog" aria-modal="true" aria-labelledby="pgate-title" onClick={(e) => e.stopPropagation()}>
        <h2 id="pgate-title">👨‍👩‍👧 Dành cho bố mẹ</h2>
        <form onSubmit={submit}>
          <p>Nhập mật khẩu tài khoản của bố mẹ để mở trang Gia đình.</p>
          <input
            ref={inputRef}
            className="kid-gate-input kid-gate-input--text"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            aria-label="Mật khẩu của bố mẹ"
          />
          {error && <p className="kid-gate-err">{error}</p>}
          <div className="kid-gate-actions">
            <button type="button" className="kid-btn kid-btn--ghost" onClick={onClose}>
              Đóng
            </button>
            <button type="submit" className="kid-btn kid-btn--big" disabled={!password || busy}>
              {busy ? "Đang mở…" : "Mở"}
            </button>
          </div>
        </form>
        <button type="button" className="kid-btn kid-btn--ghost kid-gate-switch" onClick={onSwitchChild}>
          🔁 Đổi bạn khác (không cần mật khẩu)
        </button>
        <VoiceHelp />
      </div>
    </div>
  );
}

function VoiceHelp() {
  return (
    <details className="kid-gate-help">
      <summary>🔊 Nút “Nghe” không đọc tiếng Việt / tiếng Anh?</summary>
      <p>
        Máy cần có giọng đọc tiếng Việt (và tiếng Anh cho phần Tiếng Anh — hầu hết máy đã có sẵn). Cách nhanh nhất là
        mở trang này bằng Microsoft Edge (có sẵn giọng HoaiMy, NamMinh và giọng tiếng Anh). Hoặc cài thêm:
      </p>
      <ul>
        <li>
          <b>Windows:</b> Cài đặt → Thời gian và ngôn ngữ → Giọng nói → Thêm giọng nói → Tiếng Việt, rồi mở lại trình
          duyệt.
        </li>
        <li>
          <b>Android:</b> Cài đặt → Chuyển văn bản thành giọng nói → Công cụ của Google → tải dữ liệu tiếng Việt.
        </li>
        <li>
          <b>iPad / iPhone:</b> Cài đặt → Trợ năng → Nội dung được đọc → Giọng nói → Tiếng Việt.
        </li>
      </ul>
    </details>
  );
}

// Grown-ups only: a sum a young child cannot do yet, then log out or open the full app (profile, grade, settings).
function GrownUpGate({ onClose, onLogout, onOpenFullApp, allowFullApp = true }) {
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
            {allowFullApp && (
              <button type="button" className="kid-btn kid-btn--big" onClick={onOpenFullApp}>
                ⚙️ Mở giao diện đầy đủ (đổi lớp, cài đặt)
              </button>
            )}
            <button type="button" className="kid-btn kid-btn--danger" onClick={onLogout}>
              🚪 Đăng xuất
            </button>
            <VoiceHelp />
            <button type="button" className="kid-btn kid-btn--ghost" onClick={onClose}>
              Quay lại cho bé học
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
