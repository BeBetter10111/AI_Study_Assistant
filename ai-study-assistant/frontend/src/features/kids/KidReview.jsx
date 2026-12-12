import { useCallback, useEffect, useRef, useState } from "react";
import { celebrate } from "../practice/celebrate";
import { addCardDeck, getErrorMessage, getTodayCards, listCardDecks, reviewCard } from "../../services/api";
import { KidMascot } from "./KidScenery";
import NumberPicture from "./KidVisual";
import ListenButton from "./ListenButton";
import { sayMath, speakVietnamese, useSpeakOnShow } from "./speech";
import { pictureFor } from "./visual";

// Thẻ ghi nhớ: today's review cards (Leitner boxes, scheduled and graded on the server — app/kids/flashcards.py).
// One card at a time: the learner types the answer; the first answer is what counts for the schedule. After a
// wrong answer the hint comes first and one more try is allowed; then the right answer is shown, because a review
// card is a moment to learn, not a test. Below the cards, the learner can add built-in decks. In lớp 1 each card is
// read aloud ("3 cộng 4 bằng mấy?") when it comes up; a 🔊 reads it again in every grade.

const BOXES = [
  { box: 1, icon: "🌱", name: "Mầm" },
  { box: 2, icon: "🌿", name: "Lá" },
  { box: 3, icon: "🪴", name: "Chậu cây" },
  { box: 4, icon: "🌳", name: "Cây to" },
  { box: 5, icon: "🏆", name: "Đã thuộc" },
];

const typedNumber = (value) => String(value).replace(/[\s.,]/g, "");

export default function KidReview({ grade, onStar }) {
  const [state, setState] = useState({ loading: true, error: "", cards: [], dueTotal: 0, total: 0, mastered: 0 });
  const [index, setIndex] = useState(0);
  const [value, setValue] = useState("");
  const [feedback, setFeedback] = useState(null); // {correct, hint, answer, box_icon, tries, revealed}
  const [busy, setBusy] = useState(false);
  const [score, setScore] = useState({ done: 0, right: 0 });
  const inputRef = useRef(null);
  const rewarded = useRef(false);

  const load = useCallback(() => {
    setState((s) => ({ ...s, loading: true, error: "" }));
    getTodayCards()
      .then(({ data }) => {
        setState({
          loading: false, error: "", cards: data.cards, dueTotal: data.due_total, total: data.total,
          mastered: data.mastered,
        });
        setIndex(0);
        setValue("");
        setFeedback(null);
        setScore({ done: 0, right: 0 });
        rewarded.current = false;
      })
      .catch((err) => setState((s) => ({ ...s, loading: false, error: getErrorMessage(err, "Chưa tải được thẻ.") })));
  }, []);
  useEffect(load, [load]);

  const card = state.cards[index];
  const cardQuestion = card ? `${sayMath(card.front)} bằng mấy?` : "";
  useSpeakOnShow(cardQuestion, grade === 1);
  const finished = !state.loading && state.cards.length > 0 && index >= state.cards.length;

  useEffect(() => {
    if (card && !feedback) inputRef.current?.focus();
  }, [card, feedback]);

  useEffect(() => {
    if (finished && score.done > 0 && !rewarded.current) {
      rewarded.current = true;
      celebrate(true);
      onStar?.();
    }
  }, [finished, score.done, onStar]);

  const submit = (e) => {
    e.preventDefault();
    if (!card || busy || typedNumber(value) === "") return;

    // Second try after a wrong answer: checked here against the answer the server sent back.
    if (feedback?.correct === false && !feedback.revealed) {
      const right = Number(typedNumber(value)) === feedback.answer;
      setFeedback({ ...feedback, secondTry: right ? "right" : "wrong", revealed: true });
      return;
    }

    setBusy(true);
    reviewCard(card.id, value)
      .then(({ data }) => {
        setFeedback({ ...data, revealed: data.correct });
        setScore((s) => ({ done: s.done + 1, right: s.right + (data.correct ? 1 : 0) }));
        setState((s) => ({ ...s, dueTotal: data.due_left }));
        if (!data.correct) setValue("");
      })
      .catch((err) => setFeedback({ error: getErrorMessage(err, "Chưa gửi được, em thử lại nhé.") }))
      .finally(() => setBusy(false));
  };

  const next = () => {
    setIndex((i) => i + 1);
    setValue("");
    setFeedback(null);
  };

  if (state.loading) return <p className="kid-muted kid-review-loading">Đang lấy thẻ…</p>;

  return (
    <div className="kid-review">
      {state.error && (
        <p className="note note--err" role="alert">
          {state.error}
        </p>
      )}

      {!state.error && state.cards.length === 0 && (
        <div className="kid-review-empty">
          <KidMascot size="md" mood="cheer" />
          <p className="kid-bubble">
            {state.total
              ? "Hôm nay em ôn xong hết rồi! 🎉 Mai mình ôn tiếp nhé."
              : "Em chưa có thẻ nào. Chọn một bộ thẻ bên dưới để bắt đầu nhé! 👇"}
          </p>
          {grade === 1 && (
            <ListenButton
              text={
                state.total
                  ? "Hôm nay em ôn xong hết rồi! Mai mình ôn tiếp nhé."
                  : "Em chưa có thẻ nào. Chọn một bộ thẻ bên dưới để bắt đầu nhé!"
              }
              label="Nghe"
            />
          )}
        </div>
      )}

      {card && (
        <section className="kid-flashcard" aria-live="polite">
          <div className="kid-flashcard-top">
            <span>
              Thẻ {index + 1}/{state.cards.length}
            </span>
            <span title="Thẻ đang ở hộp này">
              {card.box_icon} {card.from_mistake ? "· Bài em từng làm sai" : ""}
            </span>
          </div>
          <form className="kid-flashcard-face" onSubmit={submit}>
            <button
              type="button"
              className="kid-sp-hear kid-flashcard-hear"
              onClick={() => speakVietnamese(cardQuestion)}
              aria-label="Nghe phép tính"
              title="Nghe phép tính"
            >
              🔊
            </button>
            <span className="kid-flashcard-q">{card.front} =</span>
            <input
              ref={inputRef}
              className="kid-ws-input kid-flashcard-input"
              inputMode="numeric"
              value={value}
              onChange={(e) => setValue(e.target.value)}
              disabled={busy || feedback?.revealed}
              aria-label={`Kết quả của ${card.front}`}
            />
            {!feedback?.revealed && (
              <button type="submit" className="kid-btn kid-btn--answer" disabled={busy || typedNumber(value) === ""}>
                {feedback?.correct === false ? "🔁 Thử lại" : "✔️ Kiểm tra"}
              </button>
            )}
          </form>

          {feedback?.error && <p className="note note--err">{feedback.error}</p>}
          {feedback?.correct && (
            <p className="kid-flashcard-msg is-right">
              🎉 Đúng rồi! Thẻ lớn lên thành {feedback.box_icon}
            </p>
          )}
          {feedback && feedback.correct === false && (
            <div className="kid-flashcard-msg is-wrong">
              <p className="kid-ws-hint">💡 {feedback.hint}</p>
              {!feedback.revealed && grade != null && grade <= 2 && pictureFor(card.front) && (
                <NumberPicture {...pictureFor(card.front)} />
              )}
              {feedback.revealed && (
                <p>
                  {feedback.secondTry === "right" ? "👏 Em sửa đúng rồi! " : ""}
                  {card.front} = <b>{feedback.answer}</b>. Mai mình ôn lại thẻ này nhé!
                </p>
              )}
            </div>
          )}
          {feedback?.revealed && (
            <button type="button" className="kid-btn kid-btn--answer" onClick={next} autoFocus>
              {index + 1 < state.cards.length ? "Thẻ tiếp ➡" : "Xong 🎉"}
            </button>
          )}
        </section>
      )}

      {finished && (
        <div className="kid-review-empty">
          <KidMascot size="md" mood="cheer" />
          <p className="kid-bubble">
            Em ôn xong {score.done} thẻ, nhớ đúng {score.right} thẻ! ⭐
            {state.dueTotal > 0 ? ` Còn ${state.dueTotal} thẻ nữa đó.` : ""}
          </p>
          {state.dueTotal > 0 && (
            <button type="button" className="kid-btn kid-btn--answer" onClick={load}>
              Ôn tiếp {Math.min(state.dueTotal, 10)} thẻ ➡
            </button>
          )}
        </div>
      )}

      <Boxes total={state.total} mastered={state.mastered} />
      <Decks onAdded={load} />
    </div>
  );
}

function Boxes({ total, mastered }) {
  if (!total) return null;
  return (
    <p className="kid-review-boxes">
      {BOXES.map((b) => (
        <span key={b.box} title={b.name}>
          {b.icon}
        </span>
      ))}
      <span>
        Em có {total} thẻ, đã thuộc {mastered} thẻ 🏆
      </span>
    </p>
  );
}

function Decks({ onAdded }) {
  const [decks, setDecks] = useState([]);
  const [adding, setAdding] = useState("");
  const [message, setMessage] = useState("");

  const refresh = useCallback(() => {
    listCardDecks()
      .then(({ data }) => setDecks(data))
      .catch(() => setDecks([]));
  }, []);
  useEffect(refresh, [refresh]);

  const add = (deck) => {
    setAdding(deck.code);
    setMessage("");
    addCardDeck(deck.code)
      .then(({ data }) => {
        setMessage(
          data.added
            ? `Đã thêm ${data.added} thẻ "${deck.title}". Mỗi ngày mình ôn vài thẻ mới thôi nhé!`
            : `Em đã có đủ thẻ "${deck.title}" rồi.`,
        );
        refresh();
        onAdded?.();
      })
      .catch((err) => setMessage(getErrorMessage(err, "Chưa thêm được, em thử lại nhé.")))
      .finally(() => setAdding(""));
  };

  if (!decks.length) return null;
  return (
    <section className="kid-decks">
      <h2 className="kid-shelf-title">🃏 Thêm bộ thẻ</h2>
      {message && (
        <p className="kid-muted" role="status">
          {message}
        </p>
      )}
      <div className="kid-deck-list">
        {decks.map((d) => {
          const full = d.added >= d.size;
          return (
            <button
              key={d.code}
              type="button"
              className={`kid-deck${full ? " is-added" : ""}`}
              disabled={full || adding === d.code}
              onClick={() => add(d)}
            >
              <span className="kid-deck-title">{d.title}</span>
              <span className="kid-deck-sub">{full ? "✅ Đã có" : `${d.size} thẻ`}</span>
            </button>
          );
        })}
      </div>
    </section>
  );
}
