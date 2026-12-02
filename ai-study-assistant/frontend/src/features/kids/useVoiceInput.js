import { useCallback, useEffect, useRef, useState } from "react";
import { getSpeechStatus, transcribeSpeech } from "../../services/api";

const MIME_CANDIDATES = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"];
const pickMime = () =>
  typeof MediaRecorder === "undefined" ? "" : MIME_CANDIDATES.find((m) => MediaRecorder.isTypeSupported(m)) || "";
const extFor = (mime) => (mime.includes("mp4") ? "m4a" : mime.includes("ogg") ? "ogg" : "webm");

const MAX_SECONDS = 20; // a child's question is short; stop by itself so a forgotten mic does not keep recording

// Tap to talk, tap again to stop: the recording is sent to /speech/transcribe (Vietnamese) and the text is handed
// to `onText`. `available` is false when the browser has no microphone API or the server has speech turned off.
export default function useVoiceInput(onText) {
  const [available, setAvailable] = useState(false);
  const [state, setState] = useState("idle"); // idle | recording | working
  const [error, setError] = useState(null);
  const recorderRef = useRef(null);
  const streamRef = useRef(null);
  const chunksRef = useRef([]);
  const timerRef = useRef(null);
  const onTextRef = useRef(onText);
  onTextRef.current = onText;

  useEffect(() => {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") return undefined;
    let cancelled = false;
    getSpeechStatus()
      .then((res) => {
        if (!cancelled) setAvailable(Boolean(res.data?.enabled && res.data?.available));
      })
      .catch(() => {
        /* no speech service: the mic button stays hidden */
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const release = () => {
    clearTimeout(timerRef.current);
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
  };

  useEffect(() => () => {
    if (recorderRef.current && recorderRef.current.state !== "inactive") {
      recorderRef.current.onstop = null;
      recorderRef.current.stop();
    }
    release();
  }, []);

  const stop = useCallback(() => {
    if (recorderRef.current && recorderRef.current.state !== "inactive") recorderRef.current.stop();
  }, []);

  const start = useCallback(async () => {
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      const mime = pickMime();
      const recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
      chunksRef.current = [];
      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };
      recorder.onstop = async () => {
        release();
        const type = recorder.mimeType || mime || "audio/webm";
        const blob = new Blob(chunksRef.current, { type });
        if (!blob.size) {
          setState("idle");
          return;
        }
        setState("working");
        try {
          const res = await transcribeSpeech(blob, `cau-hoi.${extFor(type)}`, "vi");
          const text = (res.data?.text || "").trim();
          if (text) onTextRef.current(text);
          else setError("Mình chưa nghe rõ. Bạn nói lại to hơn một chút nhé!");
        } catch {
          setError("Mình chưa nghe được. Bạn thử nói lại hoặc gõ chữ nhé!");
        } finally {
          setState("idle");
        }
      };
      recorderRef.current = recorder;
      recorder.start();
      setState("recording");
      timerRef.current = setTimeout(() => recorder.state !== "inactive" && recorder.stop(), MAX_SECONDS * 1000);
    } catch {
      release();
      setState("idle");
      setError("Chưa mở được micro. Nhờ bố mẹ cho phép dùng micro nhé!");
    }
  }, []);

  const toggle = useCallback(() => {
    if (state === "recording") stop();
    else if (state === "idle") start();
  }, [state, start, stop]);

  return { available, state, error, toggle, clearError: () => setError(null) };
}
