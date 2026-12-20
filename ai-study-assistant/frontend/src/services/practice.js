import { api, formatDetail, notifyUnauthorized, parseSseFrame } from "./api";
import { getLanguage, translate } from "../i18n/language";

// ---- Member API -------------------------------------------------------------------------------------------------
export const listProblems = (params = {}) => api.get("/practice/problems", { params });
export const getProblem = (slug) => api.get(`/practice/problems/${encodeURIComponent(slug)}`);
export const submitCode = (slug, code) =>
  api.post(`/practice/problems/${encodeURIComponent(slug)}/submissions`, { code, language: "python" });
export const listMySubmissions = (slug) => api.get(`/practice/problems/${encodeURIComponent(slug)}/submissions`);
export const getSubmission = (id) => api.get(`/practice/submissions/${id}`);
export const getStats = () => api.get("/practice/me/stats");
// Practice level adapted by the RL agent + the problem it recommends next.
export const getLevel = () => api.get("/practice/me/level");
export const getBadges = () => api.get("/practice/badges");

// ---- Board (admin) API -------------------------------------------------------------------------------------------
export const adminListProblems = (status) => api.get("/practice/admin/problems", { params: status ? { status } : {} });
export const adminGetProblem = (id) => api.get(`/practice/admin/problems/${id}`);
export const adminUpdateProblem = (id, patch) => api.patch(`/practice/admin/problems/${id}`, patch);
export const adminGenerate = (topic, difficulty, count) =>
  api.post("/practice/admin/generate", { topic, difficulty, count });
export const adminJobs = () => api.get("/practice/admin/jobs");


// Opening a hint streams the real steps (read verdict -> write -> check) as Server-Sent Events.
export const requestHint = async (submissionId, level, onEvent, { signal } = {}) => {
  const response = await fetch(`${api.defaults.baseURL || ""}/practice/submissions/${submissionId}/hints`, {
    method: "POST",
    signal,
    headers: {
      "Content-Type": "application/json",
      ...(api.defaults.headers.common.Authorization
        ? { Authorization: api.defaults.headers.common.Authorization }
        : {}),
    },
    body: JSON.stringify({ level }),
  });
  if (response.status === 401) notifyUnauthorized();
  if (!response.ok || !response.body) {
    let detail = translate(getLanguage(), "Couldn't open the hint.");
    try {
      detail = formatDetail((await response.json()).detail) || detail;
    } catch {
      /* non-JSON body */
    }
    throw new Error(detail);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer = (buffer + decoder.decode(value, { stream: true })).replace(/\r\n/g, "\n");
    const frames = buffer.split("\n\n");
    buffer = frames.pop();
    frames.map(parseSseFrame).filter(Boolean).forEach(onEvent);
  }
  buffer += decoder.decode();
  const last = buffer.trim() ? parseSseFrame(buffer) : null;
  if (last) onEvent(last);
};

// ---- Live events (WebSocket) -------------------------------------------------------------------------------------
// One socket per logged-in tab. The JWT is sent as the FIRST message (never in the URL, so it is not logged).
// If the socket cannot connect (proxy, Redis down...), pages still work: they poll the submission as a fallback.
const listeners = new Set();
let socket = null;
let retryTimer = null;
let pingTimer = null;
let retryDelay = 1000;
let running = false;

const socketUrl = () => {
  const base = api.defaults.baseURL || "/api";
  const absolute = new URL(base, window.location.origin);
  absolute.protocol = absolute.protocol === "https:" ? "wss:" : "ws:";
  return `${absolute.toString().replace(/\/$/, "")}/practice/ws`;
};

const connect = () => {
  const auth = api.defaults.headers.common.Authorization;
  if (!running || !auth) return;
  let ws;
  try {
    ws = new WebSocket(socketUrl());
  } catch {
    scheduleRetry();
    return;
  }
  socket = ws;
  // Always talk to THIS socket: a reconnect or stop (e.g. React StrictMode mount/unmount) may already have
  // replaced the module-level one by the time it opens.
  ws.onopen = () => {
    if (socket !== ws) {
      ws.close(1000);
      return;
    }
    ws.send(JSON.stringify({ token: auth.replace(/^Bearer\s+/i, "") }));
    retryDelay = 1000;
    clearInterval(pingTimer);
    pingTimer = setInterval(() => ws.readyState === WebSocket.OPEN && ws.send("ping"), 25000);
  };
  ws.onmessage = (msg) => {
    try {
      const event = JSON.parse(msg.data);
      listeners.forEach((fn) => fn(event));
    } catch {
      /* ignore malformed frames */
    }
  };
  ws.onclose = (ev) => {
    if (socket !== ws) return; // an old socket closing must not schedule a second connection
    clearInterval(pingTimer);
    socket = null;
    if (ev.code !== 4401) scheduleRetry(); // 4401 = token rejected: do not hammer the server
  };
};

function scheduleRetry() {
  if (!running) return;
  clearTimeout(retryTimer);
  retryTimer = setTimeout(connect, retryDelay);
  retryDelay = Math.min(retryDelay * 2, 30000);
}

export const startPracticeSocket = () => {
  if (running) return;
  running = true;
  connect();
};

export const stopPracticeSocket = () => {
  running = false;
  clearTimeout(retryTimer);
  clearInterval(pingTimer);
  socket?.close(1000);
  socket = null;
};

export const onPracticeEvent = (fn) => {
  listeners.add(fn);
  return () => listeners.delete(fn);
};
