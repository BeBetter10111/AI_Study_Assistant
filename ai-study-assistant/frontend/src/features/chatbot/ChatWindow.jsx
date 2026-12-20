import { useEffect, useRef, useState } from "react";
import Icon from "../../components/Icons";
import MindmapPanel from "../mindmap/MindmapPanel";
import ConfidenceBadge from "./ConfidenceBadge";
import { askQuestionStream, createConversation, downloadDocument, getErrorMessage } from "../../services/api";

import { useT } from "../../i18n/useT";
function CitationSource({ citation, number }) {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const location = [
    citation.lesson && t("Lesson {n}", { n: citation.lesson }),
    citation.page_number != null && t("Page {n}", { n: citation.page_number }),
    citation.slide_number != null && t("Slide {n}", { n: citation.slide_number }),
    citation.lesson_title || citation.slide_title || citation.section_title,
  ].filter(Boolean).join(" · ");

  const download = async () => {
    setBusy(true);
    setError(null);
    try {
      const response = await downloadDocument(citation.document_id);
      const filename = response.headers["content-disposition"]?.match(/filename\*=UTF-8''(.+)/i)?.[1];
      const link = document.createElement("a");
      const url = URL.createObjectURL(response.data);
      link.href = url;
      link.download = filename ? decodeURIComponent(filename) : "source";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      setError(err.response?.status === 404 ? t("Source is no longer available.") : t("Could not download the source."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <li className="source">
      <b>[{number}]{location && ` ${location}`}</b>
      <div>{citation.content}</div>
      {citation.document_id && (
        <button type="button" className="msg-action" onClick={download} disabled={busy}>
          {busy ? t("Downloading…") : t("Download source")}
        </button>
      )}
      {error && <div role="alert">{error}</div>}
    </li>
  );
}

// conversationId / initialMessages: saved conversation (null + [] = new conversation). App changes this component's `key`
// when the user opens a different conversation, so these values only need to be read during initialization.
export default function ChatWindow({
  documentId = null,
  scopeLabel,
  hasDocuments = false,
  conversationId = null,
  initialMessages = [],
  onConversationCreated = () => {},
  onActivity = () => {},
}) {
  const t = useT();
  const [messages, setMessages] = useState(initialMessages);
  const conversationRef = useRef(conversationId);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState(null);
  const [steps, setSteps] = useState([]);
  const textareaRef = useRef(null);
  const scrollRef = useRef(null);
  const wasLoading = useRef(false);
  const abortRef = useRef(null);
  const [showMindmap, setShowMindmap] = useState(false);
  const [speakingIndex, setSpeakingIndex] = useState(null);

  // The input grows with its content (up to ~6 lines).
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [input]);

  // Always scroll to the latest message; return focus to the input when the assistant finishes responding.
  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, steps, error]);

  useEffect(() => () => {
    abortRef.current?.abort();
    if (typeof window !== "undefined" && window.speechSynthesis) window.speechSynthesis.cancel();
  }, []);

  // Read text aloud with the browser's Web Speech API (pronunciation practice for language answers).
  const speak = (text, index) => {
    const synth = typeof window !== "undefined" ? window.speechSynthesis : null;
    if (!synth || !text) return;
    if (speakingIndex === index) {
      synth.cancel();
      setSpeakingIndex(null);
      return;
    }
    synth.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    // Heuristic: Vietnamese diacritics -> vi-VN, otherwise English.
    utter.lang = /[à-ỹđ]/i.test(text) ? "vi-VN" : "en-US";
    utter.onend = () => setSpeakingIndex(null);
    utter.onerror = () => setSpeakingIndex(null);
    setSpeakingIndex(index);
    synth.speak(utter);
  };

  useEffect(() => {
    if (wasLoading.current && !isLoading) textareaRef.current?.focus();
    wasLoading.current = isLoading;
  }, [isLoading]);

  // Include history so the server can rewrite follow-up questions ("what about that?") as standalone questions.
  // Include only completed turns, up to the 6 most recent messages.
  const buildHistory = () =>
    messages
      .filter((m) => m.content && !m.partial)
      .slice(-6)
      .map((m) => ({ role: m.role, content: m.content }));

  const handleStop = () => abortRef.current?.abort();

  // `preset`: a quick reply (e.g. "Gợi ý tiếp" under a homework hint); otherwise the text box is sent.
  const handleSend = async (preset) => {
    const question = (typeof preset === "string" ? preset : input).trim();
    if (!question || isLoading) return;

    const history = buildHistory();
    const controller = new AbortController();
    abortRef.current = controller;

    // A new conversation is created on the server when the first message is sent. If creation fails, chat still works,
    // but this conversation will not be saved.
    let activeConversation = conversationRef.current;
    let saveWarning = null;
    if (!activeConversation) {
      try {
        const created = await createConversation(documentId);
        activeConversation = created.data.id;
        conversationRef.current = activeConversation;
        onConversationCreated(activeConversation);
      } catch (err) {
        console.warn("Could not create a conversation; this chat will not be saved:", err?.message);
        // Conversation limit reached (403): the assistant can still respond, but explain why this conversation was not saved.
        if (err?.response?.status === 403) {
          saveWarning = `${getErrorMessage(err, "")} ${t("This conversation will not be saved.")}`.trim();
        }
      }
    }

    const userMessage = { role: "user", content: question };
    setMessages((prev) => [...prev, userMessage]);
    if (typeof preset !== "string") setInput(""); // a quick reply keeps whatever is being typed
    setIsLoading(true);
    setError(saveWarning);
    setSteps([]);

    let collected = [];
    let answered = false;
    let failed = false;
    let streamingStarted = false;
    const upsertStep = (step) => {
      const i = collected.findIndex((s) => s.id === step.id);
      collected = i === -1 ? [...collected, step] : collected.map((s, j) => (j === i ? step : s));
      setSteps(collected);
    };
    // If a streamed answer is stopped / errors, keep the received portion and mark it as "incomplete".
    const markPartial = () => {
      if (!streamingStarted) return;
      setMessages((prev) => {
        const last = prev[prev.length - 1];
        return last?.role === "assistant" && !last.citations
          ? [...prev.slice(0, -1), { ...last, partial: true }]
          : prev;
      });
    };

    try {
      await askQuestionStream(
        question,
        documentId,
        (event) => {
          if (event.type === "step") {
            upsertStep(event);
          } else if (event.type === "token") {
            if (!streamingStarted) {
              streamingStarted = true;
              setMessages((prev) => [...prev, { role: "assistant", content: event.text }]);
            } else {
              setMessages((prev) => {
                const last = prev[prev.length - 1];
                return [...prev.slice(0, -1), { ...last, content: last.content + event.text }];
              });
            }
          } else if (event.type === "result") {
            answered = true;
            const {
              answer, citations, intent, cached, domain, tts_text: ttsText, tool_used: toolUsed,
              confidence, confidence_label: confidenceLabel, unsupported_claims: unsupportedClaims,
              invalid_citations: invalidCitations,
            } = event.data;
            const finalMsg = {
              role: "assistant", content: answer, citations, intent, cached, domain, ttsText, toolUsed, steps: collected,
              confidence, confidenceLabel, unsupportedClaims, invalidCitations,
            };
            const wasStreaming = streamingStarted;
            setMessages((prev) => (wasStreaming ? [...prev.slice(0, -1), finalMsg] : [...prev, finalMsg]));
          } else if (event.type === "error") {
            failed = true;
            markPartial();
            setError(event.detail);
          }
        },
        { history, signal: controller.signal, conversationId: activeConversation }
      );
      if (!answered && !failed) {
        markPartial();
        setError(t("The assistant did not return an answer. Please try again."));
      }
    } catch (err) {
      markPartial();
      // The user clicked "Stop": this is not an error; keep only the received portion.
      if (err?.name !== "AbortError") {
        setError(err.message || t("An error occurred while connecting to the AI assistant."));
      }
    } finally {
      abortRef.current = null;
      setIsLoading(false);
      setSteps([]);
      if (activeConversation) onActivity(); // Refresh the list (updated title and most recent ordering).
    }
  };

  const handleKeyDown = (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      handleSend();
    }
  };

  const isEmpty = messages.length === 0 && !isLoading && !error;

  return (
    <div className={`chat${isEmpty ? " chat--empty" : ""}`}>
      <div className="chat-scroll" ref={scrollRef}>
        {isEmpty ? (
          <div className="hero">
            <h1 className="hero-title">{t("What would you like to study today?")}</h1>
            <p className="hero-sub">
              {hasDocuments
                ? t("Ask anything about the documents you uploaded.")
                : t("Upload documents from the sidebar, then ask questions about their content.")}
            </p>
          </div>
        ) : (
          <div className="chat-col">
            {messages.map((message, index) =>
              message.role === "user" ? (
                <div key={index} className="msg-user">
                  {message.content}
                </div>
              ) : (
                <div key={index}>
                  <div className="msg-ai">{message.content}</div>
                  <ConfidenceBadge
                    confidence={message.confidence}
                    label={message.confidenceLabel}
                    unsupportedClaims={message.unsupportedClaims}
                    invalidCitations={message.invalidCitations}
                  />
                  {message.ttsText && typeof window !== "undefined" && window.speechSynthesis && (
                    <button type="button" className="msg-action" onClick={() => speak(message.ttsText, index)}>
                      {speakingIndex === index ? t("Stop reading") : t("Listen to pronunciation")}
                    </button>
                  )}
                  {message.intent === "homework_hint" && index === messages.length - 1 && !isLoading && (
                    // Homework coach: the learner asks for the next hint or answers in the text box.
                    <div className="msg-extra">
                      <button type="button" className="msg-action" onClick={() => handleSend("Gợi ý tiếp")}>
                        {t("💡 Gợi ý tiếp")}
                      </button>{" "}
                      <span>{t("hoặc gõ câu trả lời của bạn vào ô bên dưới ✏️")}</span>
                    </div>
                  )}
                  {message.toolUsed && <p className="msg-extra">{t("Tool used:")} {message.toolUsed}</p>}
                  {message.partial && <p className="msg-extra">{t("The answer is incomplete (stopped or interrupted).")}</p>}
                  {message.cached && (
                    <p className="msg-extra">{t("Answer from a previously asked, similar question.")}</p>
                  )}
                  {message.steps && message.steps.length > 0 && (
                    <details className="msg-extra">
                      <summary>{t("View processing steps")}</summary>
                      <StepList steps={message.steps} />
                    </details>
                  )}
                  {message.citations && message.citations.length > 0 && (
                    <details className="msg-extra">
                      <summary>{t("Citations (")}{message.citations.length})</summary>
                      <ul className="sources">
                        {message.citations.map((citation, cIndex) => (
                          <CitationSource key={cIndex} citation={citation} number={cIndex + 1} />
                        ))}
                      </ul>
                    </details>
                  )}
                </div>
              )
            )}
            {isLoading && (
              <div className="live msg-extra" role="status">
                {steps.length === 0 ? (
                  <span className="step">
                    <span className="spinner" /> {t("Starting…")}
                  </span>
                ) : (
                  <StepList steps={steps} />
                )}
              </div>
            )}
            {error && (
              <p className="note note--err chat-error" role="alert">
                {error}
              </p>
            )}
          </div>
        )}
      </div>

      <div className="composer-wrap">
        {showMindmap && documentId && (
          <MindmapPanel documentId={documentId} onClose={() => setShowMindmap(false)} />
        )}
        <div className="composer">
          <textarea
            ref={textareaRef}
            value={input}
            onChange={(event) => setInput(event.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={t("Ask a question about your documents…")}
            aria-label={t("Question")}
            rows={1}
            disabled={isLoading}
          />
          <div className="composer-bar">
            <span className="scope" title={scopeLabel}>
              {scopeLabel}
            </span>
            {documentId && (
              <button type="button" className="msg-action" onClick={() => setShowMindmap((v) => !v)} aria-pressed={showMindmap}>
                {t("Mind map")}
              </button>
            )}
            {isLoading ? (
              <button type="button" className="send" onClick={handleStop} aria-label={t("Stop answer")} title={t("Stop")}>
                <Icon name="stop" size={17} />
              </button>
            ) : (
              <button
                type="button"
                className="send"
                onClick={handleSend}
                disabled={!input.trim()}
                aria-label={t("Send question")}
              >
                <Icon name="send" size={17} />
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

function StepList({ steps }) {
  return (
    <ul className="steps">
      {steps.map((step) => (
        <li key={step.id} className="step">
          {step.status === "done" ? <Icon name="check" size={14} /> : <span className="spinner" />}
          <span>
            {step.label}
            {step.status === "done" && step.ms != null && (
              <span> · {step.ms < 1000 ? `${step.ms} ms` : `${(step.ms / 1000).toFixed(1)} s`}</span>
            )}
            {step.detail && <span className="step-detail">{step.detail}</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}
