import axios from "axios";
import { getLanguage, translate } from "../i18n/language";

// Messages for the grown-up screens, in the chosen interface language.
const tr = (text, vars) => translate(getLanguage(), text, vars);

// Where the backend lives. VITE_API_BASE_URL is baked in at build time; when it is missing (e.g. a production
// build without frontend/.env.local), default to the page's host on port 8000 — the backend port published by
// docker-compose. Without this default every request went to the frontend server itself, nginx answered with
// index.html (HTTP 200), that HTML string reached React state and the app crashed into a blank page.
const defaultApiBase = () =>
  typeof window === "undefined" ? "/api" : `${window.location.protocol}//${window.location.hostname}:8000/api`;

export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "").trim() || defaultApiBase();

export const api = axios.create({
  baseURL: API_BASE_URL,
});

export const setAuthToken = (token) => {
  if (token) {
    api.defaults.headers.common.Authorization = `Bearer ${token}`;
  } else {
    delete api.defaults.headers.common.Authorization;
  }
};

let unauthorizedHandler = null;
export const setUnauthorizedHandler = (handler) => {
  unauthorizedHandler = handler;
};

export const notifyUnauthorized = () => {
  if (api.defaults.headers.common.Authorization && unauthorizedHandler) unauthorizedHandler();
};

// An API answers JSON. A web page instead means the request never reached the backend (wrong API URL, or an SPA
// fallback / proxy page). Turn it into a normal error with a clear message instead of handing HTML to the UI.
const htmlInsteadOfJson = (response) => {
  const type = String(response?.headers?.["content-type"] || "");
  return typeof response?.data === "string" && type.includes("text/html");
};

api.interceptors.response.use(
  (response) => {
    if (!htmlInsteadOfJson(response)) return response;
    const detail = tr(
      "The API at {url} returned a web page instead of JSON. Check VITE_API_BASE_URL and that the backend is running.",
      { url: response.config?.baseURL || tr("(not set)") },
    );
    console.error(detail, response.config?.url);
    const error = new Error(detail);
    error.config = response.config;
    error.response = { status: 502, data: { detail }, headers: response.headers, config: response.config };
    return Promise.reject(error);
  },
  (error) => {
    const url = error?.config?.url || "";
    // A wrong PIN / parent password / stale family device is a 401 too, but not an expired session.
    const ownsItsErrors = url.startsWith("/auth/") || /^\/family\/(child-login|device\/profiles|kid\/unlock)/.test(url);
    if (error?.response?.status === 401 && !ownsItsErrors) notifyUnauthorized();
    return Promise.reject(error);
  }
);

// FastAPI returns `detail` as a string (HTTPException) or an ARRAY (422 validation error). Rendering an array
// of objects directly in JSX crashes React -> blank page, so always convert it to a string.
export const formatDetail = (detail) => {
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail) && detail.length) {
    return detail.map((d) => d?.msg || JSON.stringify(d)).join("; ");
  }
  return null;
};

export const getErrorMessage = (err, fallback) => {
  if (err && !err.response && err.request) {
    return tr("Cannot reach the server at {url}. Please check that the backend is running.", {
      url: api.defaults.baseURL || tr("(VITE_API_BASE_URL is not set)"),
    });
  }
  return formatDetail(err?.response?.data?.detail) || fallback;
};

// For the kids screens: a child cannot use "Input should be ..." or "Cannot reach the server at ...". The server's
// message is shown only when it is written for them (in Vietnamese, e.g. the daily time limit); otherwise `fallback`.
const VIETNAMESE = /[àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]/i;
export const kidErrorMessage = (err, fallback) => {
  if (err && !err.response && err.request) return "Chưa kết nối được. Em nhờ bố mẹ kiểm tra mạng nhé! 📶";
  const detail = formatDetail(err?.response?.data?.detail);
  return detail && VIETNAMESE.test(detail) ? detail : fallback;
};

export const registerUser = (data) =>
  api.post("/auth/register", data);

export const loginUser = (identifier, password) =>
  api.post("/auth/login", { identifier, password });

export const forgotPassword = (email) =>
  api.post("/auth/forgot-password", { email });

export const verifyResetCode = (email, code) =>
  api.post("/auth/verify-reset-code", { email, code });

export const resetPassword = (resetToken, newPassword, confirmPassword) =>
  api.post("/auth/reset-password", {
    reset_token: resetToken,
    new_password: newPassword,
    confirm_password: confirmPassword,
  });

export const getMe = () => api.get("/auth/me");

export const updateProfile = (data) => api.patch("/auth/me", data);

export const changePassword = (currentPassword, newPassword, confirmPassword) =>
  api.post("/auth/change-password", {
    current_password: currentPassword,
    new_password: newPassword,
    confirm_password: confirmPassword,
  });

// Documents and conversation history are stored on the server, so lists can be restored after a page reload.
export const listDocuments = () => api.get("/documents");

export const deleteDocument = (id) => api.delete(`/documents/${id}`);

// Admin only: every user's personal documents (to review / remove them).
export const listAllDocuments = () => api.get("/documents/admin/all");

export const listConversations = () => api.get("/conversations");

export const createConversation = (documentId = null) =>
  api.post("/conversations", { document_id: documentId });

export const getConversation = (id) => api.get(`/conversations/${id}`);

export const renameConversation = (id, title) => api.patch(`/conversations/${id}`, { title });

export const deleteConversation = (id) => api.delete(`/conversations/${id}`);

export const uploadDocument = (file) => {
  const form = new FormData();
  form.append("file", file);
  return api.post("/documents/upload", form);
};

// Shared textbook library. Learners get the ready books of their grade/series; admins get every book.
export const listLibrary = () => api.get("/documents/library");

// Admin only: add a textbook for every learner of `grade` (series = bộ sách, "chung" = every series).
export const uploadLibraryBook = (file, { grade, subject, series }) => {
  const form = new FormData();
  form.append("file", file);
  form.append("library_book", "true");
  form.append("grade_level", String(grade));
  form.append("subject", subject);
  if (series) form.append("textbook_series", series);
  return api.post("/documents/upload", form, { timeout: 600000 });
};

export const getDocumentStatus = (documentId) =>
  api.get(`/documents/${documentId}/status`);

export const downloadDocument = (documentId) =>
  api.get(`/documents/${encodeURIComponent(documentId)}/file`, { responseType: "blob" });

// Knowledge-graph mindmap for one document: { enabled, nodes, edges, ... } (backend: GET /documents/{id}/mindmap).
export const getDocumentMindmap = (documentId) =>
  api.get(`/documents/${documentId}/mindmap`);

export const askQuestion = (question, documentId = null, topK = 4) =>
  api.post("/chat/query", {
    question,
    document_id: documentId,
    top_k: topK,
  });

export const generateQuiz = (topic, numQuestions = 10, documentId = null) =>
  api.post("/quiz/generate", {
    topic,
    num_questions: numQuestions,
    document_id: documentId,
  });

export const submitQuizResult = (quizId, result) =>
  api.post(`/quiz/${quizId}/submit`, result);

// Exam-prep mode
export const generateExam = (data) => api.post("/exams/generate", data, { timeout: 300000 });
export const listExams = () => api.get("/exams");
export const getExam = (id) => api.get(`/exams/${id}`);
export const submitExam = (id, answers, durationS) =>
  api.post(`/exams/${id}/submit`, { answers, duration_s: durationS });
export const deleteExam = (id) => api.delete(`/exams/${id}`);
export const getWeakTopics = () => api.get("/exams/report/weak-topics");

// Lecturer mode
export const generateBankItems = (data) => api.post("/lecturer/bank/generate", data, { timeout: 300000 });
export const listBankItems = (params) => api.get("/lecturer/bank", { params });
export const patchBankItem = (id, data) => api.patch(`/lecturer/bank/${id}`, data);
export const deleteBankItem = (id) => api.delete(`/lecturer/bank/${id}`);
export const gradeBankAnswer = (id, answer) => api.post(`/lecturer/bank/${id}/grade`, { answer }, { timeout: 180000 });
export const composePaper = (data) => api.post("/lecturer/papers", data);
export const listPapers = () => api.get("/lecturer/papers");
export const deletePaper = (id) => api.delete(`/lecturer/papers/${id}`);
export const downloadPaper = (id, format, includeAnswers) =>
  api.get(`/lecturer/papers/${id}/export`, {
    params: { format, include_answers: includeAnswers },
    responseType: "blob",
  });

// Speaking practice (Whisper)
export const getSpeechStatus = () => api.get("/speech/status");
// Speech to text only (child mode: a learner says the question instead of typing it).
export const transcribeSpeech = (blob, filename, language = "vi") => {
  const form = new FormData();
  form.append("file", blob, filename);
  form.append("language", language);
  return api.post("/speech/transcribe", form, { timeout: 120000 });
};
export const practiceSpeech = (blob, filename, language, referenceText) => {
  const form = new FormData();
  form.append("file", blob, filename);
  form.append("language", language);
  if (referenceText) form.append("reference_text", referenceText);
  return api.post("/speech/practice", form, { timeout: 180000 });
};

// Streams the RAG pipeline as Server-Sent Events so the UI can show each real
// step ("Searching your document", ...). axios cannot stream in the browser,
// so this uses fetch. Calls onEvent({type: "step"|"result"|"error", ...}).
export const parseSseFrame = (frame) => {
  const data = frame
    .split("\n")
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).replace(/^ /, ""))
    .join("\n");
  if (!data) return null;
  try {
    return JSON.parse(data);
  } catch {
    console.warn("Ignoring malformed SSE frame:", data.slice(0, 120));
    return null;
  }
};

// options: { topK, history: [{role, content}], signal: AbortSignal }
// Pass `signal` to cancel mid-request ("Stop" button): the server detects the closed connection and stops generating the answer.
export const askQuestionStream = async (
  question,
  documentId,
  onEvent,
  { topK = 4, history = [], signal, conversationId = null } = {}
) => {
  const response = await fetch(`${api.defaults.baseURL || ""}/chat/query/stream`, {
    method: "POST",
    signal,
    headers: {
      "Content-Type": "application/json",
      ...(api.defaults.headers.common.Authorization
        ? { Authorization: api.defaults.headers.common.Authorization }
        : {}),
    },
    body: JSON.stringify({
      question,
      document_id: documentId,
      top_k: topK,
      history,
      // When conversation_id is present, the server saves the message and loads history from the DB (ignoring `history` above).
      ...(conversationId ? { conversation_id: conversationId } : {}),
    }),
  });

  if (response.status === 401) notifyUnauthorized();
  if (!response.ok || !response.body) {
    let detail = tr("An error occurred while connecting to the AI assistant.");
    try {
      detail = formatDetail((await response.json()).detail) || detail;
    } catch {
      /* non-JSON error body */
    }
    throw new Error(detail);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  const flush = (frames) => {
    for (const frame of frames) {
      const event = parseSseFrame(frame);
      if (event) onEvent(event);
    }
  };
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer = (buffer + decoder.decode(value, { stream: true })).replace(/\r\n/g, "\n");
    const frames = buffer.split("\n\n");
    buffer = frames.pop();
    flush(frames);
  }
  buffer += decoder.decode();
  if (buffer.trim()) flush([buffer]); // The final frame has no trailing blank line.
};

// --- Family accounts (backend: app/api/endpoints/family.py) -------------------------------------------------------
// Worksheet answers -> per-skill record, a hint for each mistake and a similar sum to practise again.
export const checkWorksheet = (items, complete = false) => api.post("/kids/worksheet/check", { items, complete });

// Review cards (thẻ ghi nhớ, Leitner boxes): today's due cards, one review each, built-in decks.
export const getTodayCards = () => api.get("/kids/cards/today");
export const reviewCard = (id, given) => api.post(`/kids/cards/${id}/review`, { given });

// Nhẩm nhanh: one-minute timed rounds on a built-in deck (best score per deck; wrong / slow facts become cards).
export const listDrillDecks = () => api.get("/kids/drill/decks");
export const startDrill = (code) => api.post(`/kids/drill/${code}/start`);
export const getKidRewards = () => api.get("/kids/rewards");
export const finishDrill = (code, answers) => api.post(`/kids/drill/${code}/finish`, { answers });
// Tiếng Việt practice; bank is "english" (nghe tiếng Anh), "math" (toán lớp 1), "phonics" (học vần, lớp 1), "spelling" (chính tả) or "words" (luyện từ và câu).
export const listTvTopics = (bank) => api.get(`/kids/${bank}/topics`);
export const startTvPractice = (bank, topic) => api.post(`/kids/${bank}/start`, { topic: topic || null });
export const finishTvPractice = (bank, answers) => api.post(`/kids/${bank}/finish`, { answers });
// Tiếng Anh, Học từ: the words of each topic the learner is taught, as picture cards (Luyện nghe: bank "english").
export const listEnglishWords = () => api.get("/kids/english/words");
export const listReadingPassages = () => api.get("/kids/reading/passages");
export const startReading = (passage) => api.post("/kids/reading/start", { passage: passage || null });
export const listWritingPrompts = () => api.get("/kids/writing/prompts");
export const checkWriting = (prompt, text) => api.post("/kids/writing/check", { prompt, text });
export const finishWriting = (prompt, text) => api.post("/kids/writing/done", { prompt, text });
export const listCardDecks = () => api.get("/kids/cards/decks");
export const addCardDeck = (code) => api.post(`/kids/cards/decks/${code}`);

export const listChildren = () => api.get("/family/children");
// The school admin makes pupil accounts; a parent links their child with the child's class code + PIN.
export const linkChild = (classCode, studentId, pin) =>
  api.post("/family/children/link", { class_code: classCode, student_id: studentId, pin });
export const updateChild = (id, data) => api.patch(`/family/children/${id}`, data);
export const unlinkChild = (id) => api.delete(`/family/children/${id}`);
export const getChildReport = (id, days = 7) => api.get(`/family/children/${id}/report`, { params: { days } });
export const markChildAlertsSeen = (id) => api.post(`/family/children/${id}/alerts/seen`);
export const startChildSession = (id) => api.post(`/family/children/${id}/session`);
export const setupFamilyDevice = () => api.post("/family/device");
export const getDeviceProfiles = (deviceToken) => api.post("/family/device/profiles", { device_token: deviceToken });
export const childLogin = (deviceToken, childId, pin) =>
  api.post("/family/child-login", { device_token: deviceToken, child_id: childId, pin });
export const getKidStatus = () => api.get("/family/kid/status");
export const kidHeartbeat = () => api.post("/family/kid/heartbeat");
export const parentUnlock = (password) => api.post("/family/kid/unlock", { password });

// The family device token lives on the shared device so children can sign in with their avatar + PIN.
const DEVICE_KEY = "family_device";
export const getFamilyDevice = () => localStorage.getItem(DEVICE_KEY);
export const setFamilyDevice = (token) =>
  token ? localStorage.setItem(DEVICE_KEY, token) : localStorage.removeItem(DEVICE_KEY);

// Primary school (app/school): admin manages teachers, classes and pupils; teachers make practice tests; pupils
// sign in with the class code + PIN and take them.
export const schoolAdmin = {
  listTeachers: () => api.get("/admin/school/teachers"),
  createTeacher: (data) => api.post("/admin/school/teachers", data),
  resetTeacherPassword: (id, password) => api.post(`/admin/school/teachers/${id}/password`, { password }),
  deleteTeacher: (id) => api.delete(`/admin/school/teachers/${id}`),
  listClasses: () => api.get("/admin/school/classes"),
  getClass: (id) => api.get(`/admin/school/classes/${id}`),
  createClass: (data) => api.post("/admin/school/classes", data),
  updateClass: (id, data) => api.patch(`/admin/school/classes/${id}`, data),
  newClassCode: (id) => api.post(`/admin/school/classes/${id}/code`),
  deleteClass: (id) => api.delete(`/admin/school/classes/${id}`),
  createStudent: (classId, data) => api.post(`/admin/school/classes/${classId}/students`, data),
  updateStudent: (id, data) => api.patch(`/admin/school/students/${id}`, data),
  deleteStudent: (id) => api.delete(`/admin/school/students/${id}`),
  unlinkParent: (id) => api.post(`/admin/school/students/${id}/unlink-parent`),
  searchStudents: (params) => api.get("/admin/school/students", { params }),
  rankings: (params) => api.get("/admin/school/rankings", { params }),
};

const photoForm = (files) => {
  const form = new FormData();
  files.forEach((file) => form.append("files", file));
  return form;
};

export const teacherApi = {
  myClass: () => api.get("/teacher/class"),
  curriculum: (subject, term) => api.get("/teacher/curriculum", { params: { subject, term } }),
  listExams: () => api.get("/teacher/exams"),
  createExam: (data) => api.post("/teacher/exams", data),
  getExam: (id) => api.get(`/teacher/exams/${id}`),
  deleteExam: (id) => api.delete(`/teacher/exams/${id}`),
  generateBlueprint: (id) => api.post(`/teacher/exams/${id}/blueprint/generate`),
  rejectBlueprint: (id, note) => api.post(`/teacher/exams/${id}/blueprint/reject`, { note }),
  saveBlueprint: (id, rows) => api.put(`/teacher/exams/${id}/blueprint`, { rows }),
  approveBlueprint: (id) => api.post(`/teacher/exams/${id}/blueprint/approve`),
  generatePaper: (id) => api.post(`/teacher/exams/${id}/paper/generate`),
  savePaper: (id, items) => api.put(`/teacher/exams/${id}/paper`, { items }),
  publish: (id) => api.post(`/teacher/exams/${id}/publish`),
  close: (id) => api.post(`/teacher/exams/${id}/close`),
  reopen: (id) => api.post(`/teacher/exams/${id}/reopen`),
  exportDocx: (id, answers = true) =>
    api.get(`/teacher/exams/${id}/export`, { params: { answers }, responseType: "blob" }),
  examStats: (id) => api.get(`/teacher/exams/${id}/stats`),
  // What each pupil should work on after the test.
  examAdvice: (id) => api.get(`/teacher/exams/${id}/advice`),
  adviceSeen: (id) => api.post(`/teacher/exams/${id}/advice/seen`),
  generateAdvice: (id) => api.post(`/teacher/exams/${id}/advice/generate`),
  // Tests done on paper: photos read by the AI, confirmed by the teacher.
  listPapers: (id) => api.get(`/teacher/exams/${id}/papers`),
  uploadPaper: (id, studentId, files) => {
    const form = photoForm(files);
    form.append("student_id", studentId);
    return api.post(`/teacher/exams/${id}/papers`, form);
  },
  getPaper: (id, paperId) => api.get(`/teacher/exams/${id}/papers/${paperId}`),
  paperPhoto: (id, paperId, n) => api.get(`/teacher/exams/${id}/papers/${paperId}/photos/${n}`, { responseType: "blob" }),
  confirmPaper: (id, paperId, answers) => api.post(`/teacher/exams/${id}/papers/${paperId}/confirm`, { answers }),
  returnPaper: (id, paperId) => api.post(`/teacher/exams/${id}/papers/${paperId}/return`),
  classStats: (semester) => api.get("/teacher/stats/students", { params: semester ? { semester } : {} }),
  classMastery: () => api.get("/teacher/stats/mastery"),
};

export const classProfiles = (classCode) => api.post("/school/class-login/profiles", { class_code: classCode });
export const classLogin = (classCode, studentId, pin) =>
  api.post("/school/class-login", { class_code: classCode, student_id: studentId, pin });
export const listClassExams = () => api.get("/school/exams");
export const getClassExam = (id) => api.get(`/school/exams/${id}`);
export const submitClassExam = (id, answers, startedAt) =>
  api.post(`/school/exams/${id}/submit`, { answers, started_at: startedAt });
export const submitClassExamPhotos = (id, files) => api.post(`/school/exams/${id}/photos`, photoForm(files));
export const getClassExamPhotoStatus = (id) => api.get(`/school/exams/${id}/photos`);

// A school device remembers the class code so pupils only pick their name and type their PIN.
const CLASS_KEY = "school_class_code";
export const getClassCode = () => localStorage.getItem(CLASS_KEY);
export const setClassCode = (code) => (code ? localStorage.setItem(CLASS_KEY, code) : localStorage.removeItem(CLASS_KEY));
