import { useCallback, useEffect, useRef, useState } from "react";
import { celebrate } from "../practice/celebrate";
import { finishTvPractice, kidErrorMessage, listTvTopics, startTvPractice } from "../../services/api";
import Figures from "./KidFigure";
import ListenButton from "./ListenButton";
import { KidMascot } from "./KidScenery";
import { speakParts, useSpeakOnShow } from "./speech";

// Tiếng Việt practice by choosing (app/kids/tv_practice.py): chính tả (c / k, ch / tr, dấu hỏi / ngã…) and luyện từ
// và câu (từ chỉ sự vật / hoạt động / đặc điểm, kiểu câu, dấu câu, từ trái nghĩa…). Each item is a short text with
// a gap to fill ("con _âu"), a *marked* word to judge, or a whole sentence, and two to four choices. A right choice
// moves on; a wrong one shows the right answer and the rule (or mẹo) and waits for "Tiếp" so the child reads it.
// At the end the answers go to the server, which re-checks and keeps them: missed items come back first next time,
// and the parent's report shows each topic.
// Học vần (lớp 1) runs here too. An item may come with `say` (read aloud: the word to spell, or the question for a
// child who cannot read yet) and `listen` (the word is only heard, never shown: the child picks it among the
// choices). With `readAloud` (lớp 1) each item, and what comes after an answer, is read aloud by itself.
// Toán lớp 1 by choosing (bank "math": đếm, so sánh, tách / gộp số, hình, xem giờ…) runs here as well; its items may
// carry pictures ("[[clock:3]]"), drawn by KidFigure.

const RIGHT_PAUSE_MS = 700;
const GAP = "_";

const TV_BANKS = {
  english: {
    emoji: "🔤",
    intro: "Mình cùng luyện nghe tiếng Anh nhé! 🎧 Em nghe từ, rồi chạm vào hình đúng.",
    missedTitle: "📝 Em nghe lại các từ này nhé",
    unit: "từ",
    sayLang: "en", // the item's word is English: said with an English voice; the rest stays Vietnamese
    pictureOptions: true, // the choices are pictures: drawn big
    rightPauseMs: 2600, // time to hear "Đúng rồi! cat, nghĩa là con mèo" before the next word
  },
  math: {
    emoji: "🔢",
    intro: "Mình cùng học toán nhé! 🔢 Em nghe cô đọc, nhìn hình, rồi chạm vào đáp án đúng.",
    empty: "Phần này dành cho lớp 1. Em luyện Nhẩm nhanh nhé! ⚡",
    notSpelling: true, // a gap here holds a number or a sign: "Đáp án đúng là", not "Viết đúng là"
    missedTitle: "📝 Em xem lại các câu này nhé",
    unit: "câu",
  },
  phonics: {
    emoji: "🔤",
    intro: "Mình cùng học vần nhé! 🔤 Em nghe cô đọc, nhìn hình, rồi chạm vào đáp án đúng.",
    empty: "Học vần là bài của lớp 1. Em luyện Chính tả nhé! ✍️",
    missedTitle: "📝 Em đọc lại các tiếng này nhé",
    unit: "tiếng",
  },
  spelling: {
    emoji: "✍️",
    intro:
      "Mình cùng luyện viết đúng chính tả nhé! ✍️ Em chọn chữ đúng để điền vào chỗ trống. Từ nào em viết sai, lần sau mình sẽ hỏi lại.",
    missedTitle: "📝 Em nhớ viết đúng các từ này nhé",
    unit: "từ",
  },
  words: {
    emoji: "📖",
    intro:
      "Mình cùng luyện từ và câu nhé! 📖 Em đọc kĩ câu rồi chọn đáp án đúng. Câu nào em làm sai, lần sau mình sẽ hỏi lại.",
    missedTitle: "📝 Em xem lại các câu này nhé",
    unit: "câu",
  },
};
const EMPTY = "Phần này em sẽ học từ lớp 2. Em luyện Chính tả trước nhé! ✍️";

// The picture of a "nghe và chọn" item ("🐟 cá" → "🐟"): its word must not be shown.
const pictureOf = (text) => (text.match(/\p{Extended_Pictographic}/gu) || []).join("") || "👂";

// "Chú *mèo* nằm" → Chú <b>mèo</b> nằm (and "[[clock:3]]" → a clock face)
function Marked({ text }) {
  return text
    .split("*")
    .map((part, i) => (i % 2 ? <b key={i} className="kid-sp-mark">{part}</b> : <Figures key={i} text={part} />));
}

function Phrase({ text, fill, state }) {
  if (!text.includes(GAP)) {
    return (
      <p className="kid-sp-phrase">
        <Marked text={text} />
      </p>
    );
  }
  const [before, after] = text.split(GAP);
  return (
    <p className="kid-sp-phrase">
      <Marked text={before} />
      <span className={`kid-sp-gap${state ? ` is-${state}` : ""}`}>{fill || "?"}</span>
      <Marked text={after} />
    </p>
  );
}

const rightText = (item) =>
  item.text.includes(GAP) ? item.text.replace(GAP, item.answer).replaceAll("*", "") : item.answer;

export default function KidTvPractice({ bank, onStar, readAloud = false }) {
  const config = TV_BANKS[bank];
  const [topics, setTopics] = useState(null);
  const [error, setError] = useState("");
  const [session, setSession] = useState(null); // {topic, title, items}
  const [result, setResult] = useState(null);

  const loadTopics = useCallback(() => {
    listTvTopics(bank)
      .then(({ data }) => setTopics(data))
      .catch((err) => setError(kidErrorMessage(err, "Chưa tải được bài luyện.")));
  }, [bank]);
  useEffect(loadTopics, [loadTopics]);

  const start = (topic) => {
    setError("");
    setResult(null);
    startTvPractice(bank, topic)
      .then(({ data }) => setSession(data))
      .catch((err) => setError(kidErrorMessage(err, "Chưa bắt đầu được, em thử lại nhé.")));
  };

  const finish = (answers) => {
    const topic = session.topic;
    finishTvPractice(bank, answers)
      .then(({ data }) => {
        setResult({ ...data, topic });
        if (data.star) {
          celebrate(data.correct === data.total);
          onStar?.();
        }
        loadTopics();
      })
      .catch((err) => setError(kidErrorMessage(err, "Chưa lưu được kết quả.")))
      .finally(() => setSession(null));
  };

  if (session)
    return (
      <Session
        session={session}
        config={config}
        readAloud={readAloud}
        onDone={finish}
        onQuit={() => setSession(null)}
      />
    );

  return (
    <div className="kid-drill">
      {error && (
        <p className="note note--err" role="alert">
          {error}
        </p>
      )}
      {result ? (
        <Result
          result={result}
          config={config}
          readAloud={readAloud}
          onAgain={() => start(result.topic)}
          onPick={() => setResult(null)}
        />
      ) : (
        <div className="kid-review-empty">
          <KidMascot size="md" mood="happy" />
          <p className="kid-bubble">
            {topics && topics.length === 0 ? config.empty || EMPTY : config.intro}
          </p>
          <ListenButton text={topics && topics.length === 0 ? config.empty || EMPTY : config.intro} label="Nghe" />
        </div>
      )}
      {!result && topics && topics.length > 0 && (
        <>
          <button type="button" className="kid-btn kid-btn--answer kid-sp-mix" onClick={() => start(null)}>
            🎲 Trộn các bài (nên chọn)
          </button>
          <div className="kid-deck-list">
            {topics.map((t) => (
              <button
                key={t.code}
                type="button"
                className={`kid-deck${t.weak ? " is-weak" : ""}`}
                onClick={() => start(t.code)}
              >
                <span className="kid-deck-title">{t.title}</span>
                <span className="kid-deck-sub">
                  {t.weak ? "🎯 Cần ôn thêm" : t.accuracy != null ? `✅ Đúng ${t.accuracy}%` : "Chưa luyện"}
                </span>
              </button>
            ))}
          </div>
        </>
      )}
      {!result && topics === null && !error && <p className="kid-muted">Đang tải…</p>}
    </div>
  );
}

function Session({ session, config, readAloud, onDone, onQuit }) {
  const [index, setIndex] = useState(0);
  const [answers, setAnswers] = useState([]);
  const [picked, setPicked] = useState(null); // the choice for the current item, once made
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []); // leaving mid-pause must not finish the session
  const item = session.items[index];
  const last = index === session.items.length - 1;
  const longOptions = !config.pictureOptions && item.options.some((o) => o.length > 4);

  const next = useCallback(
    (all) => {
      setPicked(null);
      if (last) onDone(all);
      else setIndex((i) => i + 1);
    },
    [last, onDone],
  );

  const choose = (option) => {
    if (picked !== null) return;
    const all = [...answers, { id: item.id, given: option }];
    setPicked(option);
    setAnswers(all);
    if (option === item.answer) timer.current = setTimeout(() => next(all), config.rightPauseMs || RIGHT_PAUSE_MS);
  };

  const wrong = picked !== null && picked !== item.answer;
  const hasGap = item.text.includes(GAP);
  // What is read aloud now: the item, then "Đúng rồi!" or the right answer with its rule.
  const english = config.sayLang === "en";
  const word = item.say ? { text: item.say, lang: config.sayLang || "vi" } : null;
  let spoken;
  if (english) {
    // The Vietnamese question, then the English word; after an answer, the word again with its meaning.
    spoken =
      picked === null
        ? [item.ask, word]
        : wrong
          ? ["Chưa đúng rồi. Đây là", word, `nghĩa là ${item.meaning}`]
          : ["Đúng rồi!", word, `nghĩa là ${item.meaning}`];
  } else {
    spoken =
      picked === null
        ? item.say
        : wrong
          ? `Chưa đúng rồi. ${hasGap && !config.notSpelling ? "Viết đúng là" : "Đáp án đúng là"}: ${rightText(item)}. ${item.rule}`
          : "Đúng rồi!";
  }
  // A word to listen to is said by itself in every grade; the rest of the reading aloud is for lớp 1.
  useSpeakOnShow(spoken, readAloud || (english && item.listen));
  return (
    <div className="kid-drill kid-drill--live">
      <div className="kid-drill-top">
        <span className="kid-drill-title">
          {config.emoji} {session.title}
        </span>
        <span>
          Câu {index + 1}/{session.items.length}
        </span>
      </div>
      <div className="kid-drill-bar" aria-hidden="true">
        <span style={{ width: `${(index / session.items.length) * 100}%` }} />
      </div>
      {item.ask && <p className="kid-sp-ask">{item.ask}</p>}
      <div
        className={`kid-drill-card kid-sp-card${wrong ? " is-wrong" : ""}${item.say && !item.listen ? " has-hear" : ""}`}
      >
        {item.listen && picked === null ? (
          <p className="kid-sp-phrase kid-sp-picture" aria-label="Nghe rồi chọn">
            {pictureOf(item.text)}
          </p>
        ) : (
          <Phrase
            text={item.text}
            fill={picked === null ? null : item.answer}
            state={picked === null ? null : wrong ? "fixed" : "right"}
          />
        )}
        {item.say && (
          <button
            type="button"
            className={`kid-sp-hear${item.listen ? " is-big" : ""}`}
            onClick={() => speakParts([word])}
            aria-label="Nghe lại"
            title="Nghe lại"
          >
            🔊
          </button>
        )}
      </div>
      {picked === null ? (
        <div className="kid-sp-options" role="group" aria-label="Chọn đáp án đúng">
          {item.options.map((o) => (
            <button
              key={o}
              type="button"
              className={`kid-sp-option${longOptions ? " is-long" : ""}${config.pictureOptions ? " is-picture" : ""}`}
              onClick={() => choose(o)}
            >
              {o}
            </button>
          ))}
        </div>
      ) : wrong ? (
        <div className="kid-sp-feedback" role="status">
          <p>
            Em chọn <s>{picked}</s>. {hasGap && !config.notSpelling ? "Viết đúng là" : "Đáp án đúng là"}: <b>{rightText(item)}</b>
          </p>
          <p className="kid-sp-rule">💡 {item.rule}</p>
          <button type="button" className="kid-btn kid-btn--answer" onClick={() => next(answers)} autoFocus>
            {last ? "Xem kết quả" : "Tiếp →"}
          </button>
        </div>
      ) : (
        <p className="kid-sp-feedback is-right" role="status">
          🎉 Đúng rồi!
          {english ? ` ${item.answer} ${item.text}: ${item.meaning}.` : hasGap ? "" : ` Đó là: ${item.answer}.`}
        </p>
      )}
      <div className="kid-drill-actions">
        <button type="button" className="kid-btn kid-btn--ghost" onClick={onQuit}>
          ↩ Chọn bài khác
        </button>
      </div>
    </div>
  );
}

function Result({ result, config, readAloud, onAgain, onPick }) {
  const rules = [...new Map(result.missed.map((m) => [m.rule, m])).values()];
  useSpeakOnShow(result.message, readAloud);
  return (
    <div className="kid-drill-result">
      <div className="kid-review-empty">
        <KidMascot size="md" mood={result.star ? "cheer" : "happy"} />
        <p className="kid-bubble">{result.message}</p>
      </div>
      <p className="kid-drill-big">
        <b>{result.correct}</b> / {result.total} {config.unit} đúng
      </p>
      {result.missed.length > 0 && (
        <section className="kid-drill-list">
          <h3>{config.missedTitle}</h3>
          <p>
            {result.missed.map((m) => (
              <span key={m.id} className="kid-drill-chip">
                <Figures text={m.full} />
              </span>
            ))}
          </p>
          {rules.map((m) => (
            <p key={m.rule} className="kid-sp-rule">
              💡 {m.rule}
            </p>
          ))}
          <p className="kid-muted">🔁 Lần sau mình sẽ hỏi lại các {config.unit} này.</p>
        </section>
      )}
      <div className="kid-drill-actions">
        <button type="button" className="kid-btn kid-btn--answer" onClick={onAgain} autoFocus>
          🔁 Luyện thêm một lượt
        </button>
        <button type="button" className="kid-btn kid-btn--ghost" onClick={onPick}>
          📋 Chọn bài khác
        </button>
      </div>
    </div>
  );
}
