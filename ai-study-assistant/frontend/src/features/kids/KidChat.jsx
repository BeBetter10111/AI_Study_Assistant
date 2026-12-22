import { useEffect, useRef, useState } from "react";
import Markdown from "../../components/Markdown";
import { celebrate } from "../practice/celebrate";
import { askQuestionStream, checkWorksheet, createConversation } from "../../services/api";
import NumberPicture from "./KidVisual";
import { pictureFor } from "./visual";
import useVoiceInput from "./useVoiceInput";
import { KidMascot } from "./KidScenery";
import ListenButton from "./ListenButton";
import { canSpeak, pickVietnameseVoice, speakable } from "./speech";

// Example questions a child can tap instead of typing, per screen and grade band.
const EXAMPLES = {
  ask: {
    low: ["Cây cần gì để sống?", "Vì sao phải đánh răng?", "Con mèo ăn gì?"],
    high: ["Vì sao có ngày và đêm?", "Vì sao phải rửa tay trước khi ăn?", "Từ \"con chó\" tiếng Anh là gì?"],
  },
  homework: {
    1: ["Cho em 5 bài tính cộng", "5 + 3 bằng mấy?", "Cho em 5 bài tính trừ"],
    2: ["Cho em 5 bài tính cộng trừ", "Lan có 15 cái kẹo, cho Hoa 7 cái. Hỏi Lan còn mấy cái kẹo?"],
    3: ["Cho em 5 bài tính nhân chia", "Viết đoạn văn tả con mèo nhà em"],
    4: ["Cho em 8 bài tính cộng trừ nhân chia", "Một hình chữ nhật dài 8 cm, rộng 5 cm. Tính chu vi."],
    5: ["Cho em 8 bài tính nhân chia", "3/4 + 1/4 = ?", "Một ô tô đi 45 km mỗi giờ. Hỏi 3 giờ đi được bao nhiêu km?"],
  },
  book: ["Bài này nói về điều gì?", "Tóm tắt bài học cho em", "Trong bài có những từ khó nào?"],
};

const HERO = {
  ask: { emoji: "🦉", title: "Em muốn hỏi gì nào?", sub: "Hỏi mình bất cứ điều gì trong sách học của em nhé!" },
  homework: {
    emoji: "✏️",
    title: "Cùng làm bài tập nào!",
    sub: "Gõ hoặc nói đề bài, hoặc xin nhiều bài một lúc (ví dụ: \"Cho em 5 bài tính cộng\"). Mình sẽ gợi ý để em tự làm được.",
  },
  book: { emoji: "📖", title: "Hỏi về cuốn sách này", sub: "Mình sẽ tìm câu trả lời trong sách cho em." },
};

// Short "how to ask" guide for the "Hỏi bài" screen: one line per tip, read easily by a 6-year-old.
const ASK_GUIDE = [
  { icon: "🎯", text: "Hỏi thật cụ thể: \"Từ 'con mèo' tiếng Anh là gì?\" dễ hơn \"Dạy em tiếng Anh\"." },
  { icon: "📚", text: "Mình trả lời theo sách học của em. Hỏi về bài học là mình giúp tốt nhất." },
  { icon: "🎤", text: "Lười gõ? Bấm nút micro 🎤 rồi nói câu hỏi." },
  { icon: "🔊", text: "Bấm \"Nghe\" để mình đọc câu trả lời cho em." },
  { icon: "✏️", text: "Có bài tập? Vào mục \"Làm bài tập\" để mình gợi ý từng bước." },
  { icon: "🙋", text: "Chưa hiểu thì hỏi tiếp: \"Giải thích dễ hơn được không?\"" },
];

function AskGuide({ open, onToggle }) {
  return (
    <div className={`kid-guide${open ? " is-open" : ""}`}>
      <button type="button" className="kid-guide-toggle" onClick={onToggle} aria-expanded={open}>
        💡 Cách hỏi mình {open ? "▲" : "▼"}
      </button>
      {open && (
        <ul className="kid-guide-list">
          {ASK_GUIDE.map((tip) => (
            <li key={tip.icon}>
              <span aria-hidden="true">{tip.icon}</span> {tip.text}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const examplesFor = (mode, grade) => {
  if (mode === "homework") return EXAMPLES.homework[grade] || EXAMPLES.homework[1];
  if (mode === "book") return EXAMPLES.book;
  return grade <= 2 ? EXAMPLES.ask.low : EXAMPLES.ask.high;
};

// Shown while waiting, so a long answer (slow model) does not look stuck.
const waitingText = (seconds, homework) =>
  seconds < 8
    ? "Mình đang suy nghĩ"
    : seconds < 25
      ? homework
        ? "Mình đang xem kĩ bài của em"
        : "Mình đang tìm trong sách"
      : "Sắp xong rồi, em đợi mình chút nhé ⏳";

// `readAloud` (Lớp 1, most cannot read or type yet): voice first. The empty screen shows a big micro button, a question
// said into it is sent at once, every example can be heard, and each answer is read aloud when it arrives.
export default function KidChat({ mode, grade, documentId = null, onStar, onTimeUp, readAloud = false }) {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState(null);
  const [lastQuestion, setLastQuestion] = useState(null);
  const [speakingIndex, setSpeakingIndex] = useState(null);
  const [voiceVi, setVoiceVi] = useState(pickVietnameseVoice);
  const [ttsNote, setTtsNote] = useState(null);
  const [waited, setWaited] = useState(0);
  const [guideOpen, setGuideOpen] = useState(false);
  const conversationRef = useRef(null);
  const abortRef = useRef(null);
  const scrollRef = useRef(null);
  const inputRef = useRef(null);
  const voice = useVoiceInput((text) => {
    if (readAloud) send(text); // nothing to read back or edit: ask right away
    else setInput((prev) => (prev ? `${prev} ${text}` : text));
  });
  const spokenRef = useRef(-1);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, isLoading, error]);

  // Voices load asynchronously in Chrome/Edge.
  useEffect(() => {
    if (!canSpeak) return undefined;
    const synth = window.speechSynthesis;
    const update = () => setVoiceVi(pickVietnameseVoice());
    update();
    synth.addEventListener?.("voiceschanged", update);
    return () => synth.removeEventListener?.("voiceschanged", update);
  }, []);

  useEffect(() => {
    if (!isLoading) {
      setWaited(0);
      return undefined;
    }
    const started = Date.now();
    const timer = setInterval(() => setWaited(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [isLoading]);

  useEffect(() => () => {
    abortRef.current?.abort();
    if (canSpeak) window.speechSynthesis.cancel();
  }, []);

  const speak = (text, index) => {
    if (!canSpeak) return;
    const synth = window.speechSynthesis;
    synth.cancel();
    if (speakingIndex === index) {
      setSpeakingIndex(null);
      return;
    }
    const voice = voiceVi || pickVietnameseVoice();
    if (!voice) {
      setTtsNote(
        "Máy này chưa có giọng đọc tiếng Việt nên mình chưa đọc được. Nhờ bố mẹ bấm nút 👨‍👩‍👧 ở góc trên để xem cách cài nhé!"
      );
      return;
    }
    setTtsNote(null);
    const utter = new SpeechSynthesisUtterance(speakable(text));
    utter.voice = voice;
    utter.lang = voice.lang;
    utter.rate = 0.9; // a little slower for young listeners
    utter.onend = () => setSpeakingIndex(null);
    utter.onerror = () => setSpeakingIndex(null);
    setSpeakingIndex(index);
    synth.speak(utter);
  };

  // Read each finished answer aloud once (readAloud only).
  useEffect(() => {
    if (!readAloud || isLoading) return;
    const i = messages.length - 1;
    const m = messages[i];
    if (m?.role === "assistant" && !m.partial && m.content && spokenRef.current !== i) {
      spokenRef.current = i;
      speak(m.content, i);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [readAloud, isLoading, messages]);

  const buildHistory = () =>
    messages
      .filter((m) => m.content && !m.partial)
      .slice(-6)
      .map((m) => ({ role: m.role, content: m.content }));

  const send = async (preset) => {
    const question = (typeof preset === "string" ? preset : input).trim();
    if (!question || isLoading) return;
    voice.clearError();

    const history = buildHistory();
    const controller = new AbortController();
    abortRef.current = controller;

    // Save the conversation on the server: the homework coach reads earlier hints from it.
    let conversationId = conversationRef.current;
    if (!conversationId) {
      try {
        const created = await createConversation(documentId);
        conversationId = created.data.id;
        conversationRef.current = conversationId;
      } catch {
        conversationId = null; // chat still works, it is just not saved
      }
    }

    setMessages((prev) => [...prev, { role: "user", content: question }]);
    if (typeof preset !== "string") setInput("");
    setLastQuestion(question);
    setIsLoading(true);
    setError(null);

    let streaming = false;
    let answered = false;
    try {
      await askQuestionStream(
        question,
        documentId,
        (event) => {
          if (event.type === "token") {
            if (!streaming) {
              streaming = true;
              setMessages((prev) => [...prev, { role: "assistant", content: event.text, partial: true }]);
            } else {
              setMessages((prev) => {
                const last = prev[prev.length - 1];
                return [...prev.slice(0, -1), { ...last, content: last.content + event.text }];
              });
            }
          } else if (event.type === "result") {
            answered = true;
            const { answer, intent } = event.data;
            const final = { role: "assistant", content: answer, intent };
            const wasStreaming = streaming;
            setMessages((prev) => (wasStreaming ? [...prev.slice(0, -1), final] : [...prev, final]));
            if (intent === "homework_correct") {
              celebrate(true);
              onStar?.();
            } else if (intent === "time_up") {
              onTimeUp?.(); // the parent's daily limit is reached: KidApp shows the "see you tomorrow" screen
            }
          } else if (event.type === "error") {
            answered = true;
            setError("Ôi, mình đang hơi bận. Bạn đợi một chút rồi thử lại nhé!");
          }
        },
        { history, signal: controller.signal, conversationId }
      );
      if (!answered) setError("Mình chưa trả lời được. Bạn thử lại nhé!");
    } catch (err) {
      if (err?.name !== "AbortError") setError("Ôi, có lỗi kết nối rồi. Bạn thử lại nhé!");
    } finally {
      abortRef.current = null;
      setIsLoading(false);
    }
  };

  const retry = () => {
    if (!lastQuestion) return;
    // Drop the unanswered question so it is not shown twice.
    setMessages((prev) => {
      const last = prev[prev.length - 1];
      return last?.role === "user" ? prev.slice(0, -1) : prev.filter((m) => !m.partial);
    });
    send(lastQuestion);
  };

  const onKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  };

  const hero = HERO[mode] || HERO.ask;
  const isEmpty = messages.length === 0 && !isLoading && !error;
  const lastIndex = messages.length - 1;

  return (
    <div className="kid-chat">
      <div className="kid-chat-scroll" ref={scrollRef}>
        {isEmpty ? (
          <div className="kid-hero">
            <div className="kid-hero-emoji" aria-hidden="true">
              {hero.emoji}
            </div>
            <h1 className="kid-hero-title">{hero.title}</h1>
            {readAloud ? (
              <ListenButton text={`${hero.title} Em bấm nút micro rồi nói câu hỏi nhé. Hoặc chạm vào một câu bên dưới.`} label="Nghe" />
            ) : (
              <p className="kid-hero-sub">{hero.sub}</p>
            )}
            {readAloud && voice.available && (
              <button
                type="button"
                className={`kid-mic kid-mic--hero${voice.state === "recording" ? " is-on" : ""}`}
                onClick={voice.toggle}
                disabled={voice.state === "working"}
                aria-label={voice.state === "recording" ? "Dừng nói" : "Bấm để nói"}
              >
                <span aria-hidden="true">{voice.state === "recording" ? "⏹️" : "🎤"}</span>
                <span className="kid-mic-label">
                  {voice.state === "recording" ? "Nói xong bấm lại" : voice.state === "working" ? "Đang nghe…" : "Bấm để nói"}
                </span>
              </button>
            )}
            {readAloud && voice.error && <p className="kid-voice-note is-err">{voice.error}</p>}
            <p className="kid-try">{readAloud ? "Hoặc chạm vào một câu hỏi:" : "Thử bấm một câu nhé:"}</p>
            <div className="kid-chips">
              {examplesFor(mode, grade).map((q, i) =>
                readAloud ? (
                  <span key={q} className="kid-chip-row" style={{ "--i": i }}>
                    <button type="button" className="kid-chip" onClick={() => send(q)}>
                      {q}
                    </button>
                    <ListenButton text={q} label="Nghe" />
                  </span>
                ) : (
                  <button key={q} type="button" className="kid-chip" style={{ "--i": i }} onClick={() => send(q)}>
                    {q}
                  </button>
                )
              )}
            </div>
            {mode === "ask" && !readAloud && <AskGuide open={guideOpen} onToggle={() => setGuideOpen((v) => !v)} />}
          </div>
        ) : (
          <div className="kid-col">
            {messages.map((m, i) =>
              m.role === "user" ? (
                <div key={i} className="kid-msg kid-msg--user">
                  {m.content}
                </div>
              ) : (
                <AssistantMessage
                  key={i}
                  message={m}
                  grade={grade}
                  isLast={i === lastIndex && !isLoading}
                  speaking={speakingIndex === i}
                  onSpeak={() => speak(m.content, i)}
                  onMoreHint={() => send("Gợi ý tiếp")}
                  onAnswer={() => inputRef.current?.focus()}
                  onStar={() => {
                    celebrate(true);
                    onStar?.();
                  }}
                />
              )
            )}
            {isLoading && !messages[lastIndex]?.partial && (
              <div className="kid-thinking" role="status">
                <KidMascot size="sm" mood="think" /> {waitingText(waited, mode === "homework")}
                <span className="kid-dots" aria-hidden="true">
                  <i />
                  <i />
                  <i />
                </span>
              </div>
            )}
            {ttsNote && (
              <div className="kid-error" role="status">
                <span>🔇 {ttsNote}</span>
                <button type="button" className="kid-btn kid-btn--ghost" onClick={() => setTtsNote(null)}>
                  Đã hiểu
                </button>
              </div>
            )}
            {error && (
              <div className="kid-error" role="alert">
                <span>{error}</span>
                {lastQuestion && !isLoading && (
                  <button type="button" className="kid-btn kid-btn--ghost" onClick={retry}>
                    🔄 Thử lại
                  </button>
                )}
              </div>
            )}
          </div>
        )}
      </div>

      <div className="kid-composer-wrap">
        {mode === "ask" && !isEmpty && (
          <AskGuide open={guideOpen} onToggle={() => setGuideOpen((v) => !v)} />
        )}
        {(voice.state === "recording" || voice.state === "working" || voice.error) && (
          <p className={`kid-voice-note${voice.error ? " is-err" : ""}`} role="status">
            {voice.error ||
              (voice.state === "recording"
                ? "🎙️ Mình đang nghe… Nói xong thì bấm lại nút micro nhé!"
                : "✨ Đang chuyển giọng nói thành chữ…")}
          </p>
        )}
        <div className="kid-composer">
          {voice.available && (
            <button
              type="button"
              className={`kid-mic${voice.state === "recording" ? " is-on" : ""}`}
              onClick={voice.toggle}
              disabled={isLoading || voice.state === "working"}
              aria-label={voice.state === "recording" ? "Dừng nói" : "Bấm để nói"}
              title={voice.state === "recording" ? "Dừng nói" : "Bấm để nói"}
            >
              {voice.state === "recording" ? "⏹️" : "🎤"}
            </button>
          )}
          <textarea
            ref={inputRef}
            className="kid-input"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder={mode === "homework" ? "Gõ đề bài hoặc câu trả lời của em…" : "Em muốn hỏi gì nào?"}
            aria-label="Câu hỏi của em"
            rows={1}
            disabled={isLoading}
          />
          <button
            type="button"
            className="kid-send"
            onClick={() => send()}
            disabled={isLoading || !input.trim()}
            aria-label="Gửi"
          >
            Gửi ➤
          </button>
        </div>
      </div>
    </div>
  );
}

// One assistant reply. Homework replies ("💡 Gợi ý 1/3", "✅ Lời giải") become cards with big buttons, so a child
// never has to type "gợi ý tiếp".
const WS_RE = /<!--ws:(\[.*?\])-->/s;

// A generated worksheet: the sums come with their answers, so the boxes are checked right here, instantly.
// Each check is also sent to the server (checkWorksheet), which records it per skill and answers every mistake with
// a hint about the step to fix and a similar sum. Once a wrong sum is fixed, that similar sum is added below as
// "Luyện thêm", so the learner shows they got it and did not just copy the fix. After a second miss in a row on the
// same skill the server also sends a worked example (another sum solved step by step). Sums the server picked from
// the learner's history are tagged: "t": "weak" (a skill they often get wrong), "t": "up" (a step up after mastery).
// If the server cannot be reached the worksheet works exactly as before, just without hints.
const MAX_EXTRA_ROWS = 5;
const ITEM_TAGS = { weak: "🎯 Ôn phần em hay sai", up: "🚀 Thử thách" };
// Story problems (toán có lời văn) carry the story "w", its unit "u" and template "k"; the learner sees the story, never
// the sum "q". A right answer shows the "Bài giải" written the way it is in an exercise book.

// Answers are whole numbers; accept "12.345", "12,345" or "12 345" (thousands separators).
const typedNumber = (value) => String(value).replace(/[\s.,]/g, "");

// Lớp 1–2: a sum that can be drawn has a "👀 Xem hình" button (que tính / chấm theo nhóm, see KidVisual.jsx).
const PICTURE_MAX_GRADE = 2;

function Worksheet({ items, grade, onAllCorrect }) {
  const [rows, setRows] = useState(() => items.map((it) => ({ ...it, retry: false })));
  const [values, setValues] = useState(() => items.map(() => ""));
  const [marks, setMarks] = useState(() => items.map(() => null)); // null | true | false, as of the last check
  const [hints, setHints] = useState({}); // row index -> hint for its last wrong answer
  const [examples, setExamples] = useState({}); // row index -> worked example { q, steps } after a repeated miss
  const [solutions, setSolutions] = useState({}); // row index -> Bài giải lines of a story problem answered right
  const [pictures, setPictures] = useState({}); // row index -> picture shown
  const canPicture = (it) => grade != null && grade <= PICTURE_MAX_GRADE && !it.w && pictureFor(it.q) !== null;
  const [checked, setChecked] = useState(false);
  const sent = useRef({}); // row index -> value last sent to the server (re-checking does not record it twice)
  const pendingRetry = useRef({}); // row index -> similar sum to add once that row is fixed
  const added = useRef(new Set()); // rows whose similar sum is already added
  const rewarded = useRef(false);

  const ok = (i) => {
    const typed = typedNumber(values[i]);
    return typed !== "" && Number(typed) === rows[i].a;
  };

  const check = () => {
    const nextMarks = rows.map((_, i) => (typedNumber(values[i]) === "" ? null : ok(i)));
    setMarks(nextMarks);
    setChecked(true);

    // Fixed rows release the similar sum the server gave for their earlier mistake.
    const extra = [];
    let room = MAX_EXTRA_ROWS - rows.filter((r) => r.retry).length;
    rows.forEach((_, i) => {
      const retry = pendingRetry.current[i];
      if (nextMarks[i] && retry && !added.current.has(i) && room > 0) {
        added.current.add(i);
        extra.push({
          q: retry.q, a: retry.a, s: retry.s, k: retry.k, w: retry.w, u: retry.u, retry: true, easier: retry.easier,
        });
        room -= 1;
      }
    });
    if (extra.length) {
      setRows((r) => [...r, ...extra]);
      setValues((v) => [...v, ...extra.map(() => "")]);
      setMarks((m) => [...m, ...extra.map(() => null)]);
    }

    // Every sum right: the server gives the star (it re-checks the answers sent with `complete`).
    const allRight = !extra.length && nextMarks.every((m) => m === true);
    const complete = allRight && !rewarded.current;
    if (complete) rewarded.current = true;

    const toSend = rows
      .map((row, i) => ({
        i,
        q: row.q,
        given: values[i],
        source: row.w ? "word" : row.retry ? "retry" : "worksheet",
        k: row.w ? row.k : undefined,
      }))
      .filter(({ i, given }) => typedNumber(given) !== "" && sent.current[i] !== given);
    if (!toSend.length) {
      if (complete) rewarded.current = false; // nothing new to send: no star this time
      return;
    }
    toSend.forEach(({ i, given }) => {
      sent.current[i] = given;
    });
    checkWorksheet(toSend.map(({ q, given, source, k }) => ({ q, given, source, k })), complete)
      .then(({ data }) => {
        if (data.star) onAllCorrect?.();
        const nextHints = {};
        const nextExamples = {};
        const nextSolutions = {};
        data.results.forEach((res, k) => {
          const i = toSend[k].i;
          nextHints[i] = res.error?.hint || null;
          nextExamples[i] = res.example || null;
          nextSolutions[i] = res.solution || null;
          if (res.retry && !pendingRetry.current[i]) pendingRetry.current[i] = res.retry;
        });
        setHints((h) => ({ ...h, ...nextHints }));
        setExamples((e) => ({ ...e, ...nextExamples }));
        setSolutions((x) => ({ ...x, ...nextSolutions }));
      })
      .catch(() => {
        // Offline / server error: the instant ✅/❌ above is enough; allow these answers to be sent again.
        toSend.forEach(({ i }) => {
          delete sent.current[i];
        });
        if (complete) rewarded.current = false; // the star was not saved: the next check may try again
      });
  };

  const right = marks.filter((m) => m === true).length;

  return (
    <div className="kid-worksheet">
      {rows.map((it, i) => (
        <div key={i} className={`kid-ws-item${it.retry ? " kid-ws-item--retry" : ""}`}>
          {it.retry && (
            <span className="kid-ws-tag">🔁 Luyện thêm{it.easier ? " (bài dễ hơn một chút)" : ""}</span>
          )}
          {!it.retry && ITEM_TAGS[it.t] && (
            <span className={`kid-ws-tag kid-ws-tag--${it.t}`}>{ITEM_TAGS[it.t]}</span>
          )}
          {it.w && (
            <p className="kid-ws-story">
              <strong>Bài {i + 1}.</strong> {it.w}
            </p>
          )}
          <div className="kid-ws-row">
            <span className="kid-ws-q">{it.w ? "Trả lời:" : `${i + 1}. ${it.q} =`}</span>
            <input
              className="kid-ws-input"
              inputMode="numeric"
              value={values[i]}
              onChange={(e) => {
                const value = e.target.value;
                setValues((v) => v.map((x, j) => (j === i ? value : x)));
                setMarks((m) => m.map((x, j) => (j === i ? null : x)));
                setHints((h) => ({ ...h, [i]: null }));
                setExamples((e) => ({ ...e, [i]: null }));
                setSolutions((x) => ({ ...x, [i]: null }));
              }}
              aria-label={`Kết quả bài ${i + 1}`}
            />
            {it.u && <span className="kid-ws-unit">{it.u}</span>}
            {marks[i] !== null && <span aria-hidden="true">{marks[i] ? "✅" : "❌"}</span>}
            {canPicture(it) && marks[i] !== true && (
              <button
                type="button"
                className={`kid-ws-pic-btn${marks[i] === false ? " is-help" : ""}`}
                onClick={() => setPictures((p) => ({ ...p, [i]: !p[i] }))}
                aria-expanded={Boolean(pictures[i])}
              >
                {pictures[i] ? "🙈 Ẩn hình" : "👀 Xem hình"}
              </button>
            )}
          </div>
          {pictures[i] && canPicture(it) && marks[i] !== true && <NumberPicture {...pictureFor(it.q)} />}
          {marks[i] === false && hints[i] && (
            <p className="kid-ws-hint" role="note">
              💡 {hints[i]}
            </p>
          )}
          {marks[i] === false && examples[i] && (
            <div className="kid-ws-example" role="note">
              {it.w ? (
                <>
                  <p className="kid-ws-example-title">📖 Xem cách giải bài giống vậy:</p>
                  <p className="kid-ws-story">{examples[i].q}</p>
                  <SolutionLines lines={examples[i].steps} />
                  <p className="kid-ws-example-tip">Giờ em giải bài của mình theo cách như trên nhé!</p>
                </>
              ) : (
                <>
                  <p className="kid-ws-example-title">📖 Xem cách làm bài giống vậy: {examples[i].q}</p>
                  <ol>
                    {examples[i].steps.map((step, k) => (
                      <li key={k}>{step}</li>
                    ))}
                  </ol>
                  <p className="kid-ws-example-tip">Giờ em làm lại bài của mình theo từng bước như trên nhé!</p>
                </>
              )}
            </div>
          )}
          {marks[i] === true && solutions[i] && (
            <div className="kid-ws-solution" role="note">
              <SolutionLines lines={solutions[i]} />
            </div>
          )}
        </div>
      ))}
      <button type="button" className="kid-btn kid-btn--answer" onClick={check}>
        ✔️ Kiểm tra
      </button>
      {checked && (
        <p className="kid-ws-result" role="status">
          {right === rows.length
            ? "🎉 Giỏi quá, em làm đúng hết rồi!"
            : `Em đúng ${right}/${rows.length} bài. Đọc gợi ý 💡 rồi sửa các bài ❌, làm thêm bài 🔁 nhé! 💪`}
        </p>
      )}
    </div>
  );
}

// "Bài giải" of a story problem: câu lời giải, phép tính (đơn vị), đáp số.
function SolutionLines({ lines }) {
  return (
    <div className="kid-ws-bai-giai">
      <p className="kid-ws-bai-giai-head">Bài giải</p>
      {lines.map((line, k) => (
        <p key={k} className={k === lines.length - 1 ? "kid-ws-dap-so" : undefined}>
          {line}
        </p>
      ))}
    </div>
  );
}

function AssistantMessage({ message, grade, isLast, speaking, onSpeak, onMoreHint, onAnswer, onStar }) {
  const { intent } = message;
  const wsMatch = intent === "homework_worksheet" ? WS_RE.exec(message.content || "") : null;
  let worksheet = null;
  if (wsMatch) {
    try {
      worksheet = JSON.parse(wsMatch[1]);
    } catch {
      worksheet = null;
    }
  }
  const content = (message.content || "").replace(WS_RE, "").trim();
  const lines = (content || "").split("\n");
  const isCard = intent === "homework_hint" || intent === "homework_solution";
  const heading = isCard ? lines[0].replace(/:$/, "") : null;
  const body = isCard ? lines.slice(1).join("\n").trim() : content;

  const variant =
    intent === "homework_hint"
      ? "hint"
      : intent === "homework_solution"
        ? "solution"
        : intent === "homework_correct"
          ? "correct"
          : intent === "safety"
            ? "care"
            : "plain";

  return (
    <div className="kid-ai-row">
      <KidMascot size="sm" mood={variant === "correct" ? "cheer" : "happy"} />
      <div className={`kid-msg kid-msg--ai kid-msg--${variant}`}>
        {intent === "homework_correct" && (
          <div className="kid-star-pop" aria-hidden="true">
            ⭐ +1
          </div>
        )}
        {heading && <div className="kid-card-head">{heading}</div>}
        {worksheet ? (
          <>
            {content
              .split("\n")
              .filter((line) => line.trim() && !/^\d+\.\s/.test(line))
              .map((line, i) => (
                <p key={i}>{line}</p>
              ))}
            <Worksheet items={worksheet} grade={grade} onAllCorrect={onStar} />
          </>
        ) : (
          <Markdown text={body || ""} className="kid-md" />
        )}
        <div className="kid-msg-actions">
          {canSpeak && !message.partial && (
            <button type="button" className="kid-btn kid-btn--ghost" onClick={onSpeak} aria-pressed={speaking}>
              {speaking ? "⏹️ Dừng đọc" : "🔊 Nghe"}
            </button>
          )}
          {intent === "homework_hint" && isLast && (
            <>
              <button type="button" className="kid-btn kid-btn--hint" onClick={onMoreHint}>
                💡 Gợi ý tiếp
              </button>
              <button type="button" className="kid-btn kid-btn--answer" onClick={onAnswer}>
                ✏️ Em trả lời
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
