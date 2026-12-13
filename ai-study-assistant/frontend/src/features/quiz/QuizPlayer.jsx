import { useEffect, useState } from "react";
import { generateQuiz, getErrorMessage, submitQuizResult } from "../../services/api";

import { useT } from "../../i18n/useT";
const STATUS = {
  IDLE: "idle",
  LOADING: "loading",
  PLAYING: "playing",
  FINISHED: "finished",
  ERROR: "error",
};

const DIFFICULTY_LABEL = {
  easy: { text: "Easy", tone: "ok" },
  medium: { text: "Medium", tone: "warn" },
  hard: { text: "Hard", tone: "err" },
};

export default function QuizPlayer({ documentId = null, scopeLabel, prefillTopic = "" }) {
  const t = useT();
  const [topic, setTopic] = useState("");
  // Exam-prep mode can send the user here with a weak topic to practise.
  useEffect(() => {
    if (prefillTopic) setTopic(prefillTopic);
  }, [prefillTopic]);
  const [numQuestions, setNumQuestions] = useState(5);
  const [status, setStatus] = useState(STATUS.IDLE);
  const [errorMessage, setErrorMessage] = useState(null);

  const [quizId, setQuizId] = useState(null);
  const [questions, setQuestions] = useState([]);
  const [currentIndex, setCurrentIndex] = useState(0);
  const [selectedOption, setSelectedOption] = useState(null);
  const [isAnswerRevealed, setIsAnswerRevealed] = useState(false);
  const [hintsUsedThisQuestion, setHintsUsedThisQuestion] = useState(0);
  const [questionStartedAt, setQuestionStartedAt] = useState(null);
  const [score, setScore] = useState(0);

  
  // Current difficulty (determined by the backend from the user's RL state)
  const [currentDifficulty, setCurrentDifficulty] = useState(null);
  // Next difficulty (returned after each submission and used to display a notification)
  const [nextDifficulty, setNextDifficulty] = useState(null);

  const handleGenerate = async () => {
    if (!topic.trim()) return;

    setStatus(STATUS.LOADING);
    setErrorMessage(null);
    setNextDifficulty(null);
    try {
      // The backend determines difficulty from the RL state — the client does not need to send it.
      const response = await generateQuiz(topic.trim(), numQuestions, documentId);
      const { quiz_id, questions: generatedQuestions, difficulty } = response.data;

      if (!generatedQuestions || generatedQuestions.length === 0) {
        throw new Error(t("No questions could be generated for this topic."));
      }

      setQuizId(quiz_id);
      setQuestions(generatedQuestions);
      setCurrentDifficulty(difficulty);   // ← Save the difficulty selected by the backend.
      setCurrentIndex(0);
      setScore(0);
      setSelectedOption(null);
      setIsAnswerRevealed(false);
      setHintsUsedThisQuestion(0);
      setQuestionStartedAt(Date.now());
      setStatus(STATUS.PLAYING);
    } catch (err) {
      const detail =
        getErrorMessage(err, err.message || t("Could not generate the quiz."));
      setErrorMessage(detail);
      setStatus(STATUS.ERROR);
    }
  };

  const currentQuestion = questions[currentIndex];

  const handleSelectOption = (optionIndex) => {
    if (isAnswerRevealed) return;
    setSelectedOption(optionIndex);
  };

  const handleUseHint = () => {
    if (isAnswerRevealed) return;
    setHintsUsedThisQuestion((prev) => prev + 1);
  };

  const handleSubmitAnswer = async () => {
    if (selectedOption === null || isAnswerRevealed) return;

    const isCorrect = selectedOption === currentQuestion.correct_index;
    const responseTimeS = questionStartedAt
      ? (Date.now() - questionStartedAt) / 1000
      : 0;

    setIsAnswerRevealed(true);
    if (isCorrect) setScore((prev) => prev + 1);

    try {
      const res = await submitQuizResult(quizId, {
        document_id: documentId,
        is_correct: isCorrect,
        response_time_s: responseTimeS,
        hints_used: hintsUsedThisQuestion,
      });
      // ← Save next_difficulty to display feedback to the user.
      if (res.data?.next_difficulty) {
        setNextDifficulty(res.data.next_difficulty);
      }
    } catch {
      console.warn("Could not send quiz results to the server.");
    }
  };

  const handleNext = () => {
    if (currentIndex + 1 >= questions.length) {
      setStatus(STATUS.FINISHED);
      return;
    }
    setCurrentIndex((prev) => prev + 1);
    setSelectedOption(null);
    setIsAnswerRevealed(false);
    setHintsUsedThisQuestion(0);
    setNextDifficulty(null);
    setQuestionStartedAt(Date.now());
  };

  const handleRestart = () => {
    setStatus(STATUS.IDLE);
    setQuestions([]);
    setQuizId(null);
    setCurrentDifficulty(null);
    setNextDifficulty(null);
  };

  // -------------------------------------------------------------------------
  // Render: IDLE / LOADING / ERROR
  // -------------------------------------------------------------------------
  if (status === STATUS.IDLE || status === STATUS.LOADING || status === STATUS.ERROR) {
    const isLoading = status === STATUS.LOADING;
    return (
      <div className="page">
        <header className="page-head">
          <h1 className="page-title">{t("Create a multiple-choice quiz")}</h1>
          <p className="page-sub">{t("Enter a topic and questions will be generated from your documents.")}</p>
        </header>

        <form
          className="card card-pad"
          style={{ display: "grid", gap: 18 }}
          onSubmit={(event) => {
            event.preventDefault();
            if (!isLoading) handleGenerate();
          }}
        >
          <div className="field">
            <label className="label" htmlFor="quiz-topic">
              {t("Topic")}
            </label>
            <input
              id="quiz-topic"
              className="input"
              placeholder={t("Example: Stack data structure")}
              value={topic}
              onChange={(event) => setTopic(event.target.value)}
              disabled={isLoading}
            />
          </div>
          <div className="field">
            <label className="label" htmlFor="quiz-count">
              {t("Number of questions")}
            </label>
            <input
              id="quiz-count"
              className="input input--num"
              type="number"
              min={1}
              max={50}
              value={numQuestions}
              onChange={(event) => setNumQuestions(Number(event.target.value))}
              disabled={isLoading}
            />
          </div>
          <p className="field-hint">
            {t("Scope: {scope}. Difficulty automatically adjusts based on your results.", { scope: scopeLabel })}
          </p>
          {errorMessage && (
            <p className="note note--err" role="alert">
              {errorMessage}
            </p>
          )}
          <div className="actions">
            <button type="submit" className="btn btn--primary btn--lg" disabled={isLoading || !topic.trim()}>
              {isLoading ? t("Generating…") : t("Generate quiz")}
            </button>
          </div>
        </form>
      </div>
    );
  }

  // -------------------------------------------------------------------------
  // Render: FINISHED
  // -------------------------------------------------------------------------
  if (status === STATUS.FINISHED) {
    const pct = Math.round((score / questions.length) * 100);
    const next = nextDifficulty ? DIFFICULTY_LABEL[nextDifficulty] : null;
    return (
      <div className="page">
        <header className="page-head">
          <h1 className="page-title">{t("Results")}</h1>
          <p className="page-sub">{t("You completed the quiz.")}</p>
        </header>
        <section className="card card-pad" style={{ display: "grid", gap: 16 }}>
          <div>
            <div className="result-score">
              {score}/{questions.length}
            </div>
            <p className="page-sub">{t("You answered {pct}% correctly.", { pct })}</p>
          </div>
          {next && (
            <p>
              {t("Next difficulty:")} <span className={`badge badge--${next.tone}`}>{t(next.text)}</span>
            </p>
          )}
          <div className="actions">
            <button type="button" className="btn btn--primary btn--lg" onClick={handleRestart}>
              {t("Create another quiz")}
            </button>
          </div>
        </section>
      </div>
    );
  }

  // -------------------------------------------------------------------------
  // Render: PLAYING
  // -------------------------------------------------------------------------
  const diffLabel = currentDifficulty ? DIFFICULTY_LABEL[currentDifficulty] : null;
  const answered = currentIndex + (isAnswerRevealed ? 1 : 0);

  return (
    <div className="page">
      <div className="quiz-meta">
        <span>
          {t("Question")} {currentIndex + 1}/{questions.length}
        </span>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 10 }}>
          {diffLabel && <span className={`badge badge--${diffLabel.tone}`}>{t(diffLabel.text)}</span>}
          Score: {score}
        </span>
      </div>
      <div
        className="progress"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={questions.length}
        aria-valuenow={answered}
      >
        <div style={{ width: `${(answered / questions.length) * 100}%` }} />
      </div>

      <h2 className="question">{currentQuestion.question}</h2>

      <div className="options">
        {currentQuestion.options.map((option, index) => {
          const isSelected = selectedOption === index;
          const isCorrectOption = index === currentQuestion.correct_index;
          let tone = "";
          if (isAnswerRevealed && isCorrectOption) tone = " option--correct";
          else if (isAnswerRevealed && isSelected && !isCorrectOption) tone = " option--wrong";
          else if (isSelected) tone = " option--selected";

          return (
            <button
              key={index}
              type="button"
              className={`option${tone}`}
              aria-pressed={isSelected}
              onClick={() => handleSelectOption(index)}
              disabled={isAnswerRevealed}
            >
              <span className="option-key">{String.fromCharCode(65 + index)}</span>
              <span>{option}</span>
            </button>
          );
        })}
      </div>

      {isAnswerRevealed && (
        <>
          <p className="explain">{currentQuestion.explanation}</p>
          {/* Show RL feedback immediately after submitting an answer. */}
          {nextDifficulty && (
            <p className="field-hint" style={{ marginTop: 10 }}>
              {nextDifficulty === currentDifficulty
                ? t("Difficulty unchanged: {level}", { level: t(DIFFICULTY_LABEL[nextDifficulty]?.text || "") })
                : nextDifficulty === "hard" ||
                    DIFFICULTY_LEVELS.indexOf(nextDifficulty) > DIFFICULTY_LEVELS.indexOf(currentDifficulty)
                  ? t("Increased: {level}", { level: t(DIFFICULTY_LABEL[nextDifficulty]?.text || "") })
                  : t("Decreased: {level}", { level: t(DIFFICULTY_LABEL[nextDifficulty]?.text || "") })}
            </p>
          )}
        </>
      )}

      <div className="quiz-actions">
        {!isAnswerRevealed && (
          <button type="button" className="btn btn--lg" onClick={handleUseHint}>
            {t("Use hint (")}{hintsUsedThisQuestion})
          </button>
        )}
        {!isAnswerRevealed ? (
          <button
            type="button"
            className="btn btn--primary btn--lg"
            onClick={handleSubmitAnswer}
            disabled={selectedOption === null}
          >
            {t("Submit answer")}
          </button>
        ) : (
          <button type="button" className="btn btn--primary btn--lg" onClick={handleNext}>
            {currentIndex + 1 >= questions.length ? t("View results") : t("Next question")}
          </button>
        )}
      </div>
    </div>
  );
}

// Internal reference for calculating the difficulty direction (avoids a circular import).
const DIFFICULTY_LEVELS = ["easy", "medium", "hard"];
