"""The LLM server, always reached over HTTP so that several services share one loaded model.

* ``LLM_BACKEND=ollama``: Ollama's own API.
* ``LLM_BACKEND=vllm``: a separate ``vllm serve`` process (OpenAI-compatible API). GPU, quantization and speculative
  decoding are options of that server, not of the services.
"""
import json
import logging
from typing import Any, Dict, Iterator, List, Optional

import httpx
from pydantic import BaseModel, ValidationError

from asa_common.config import settings

logger = logging.getLogger(__name__)

SUPPORTED_BACKENDS = ("vllm", "ollama")
STRUCTURED_MAX_TOKENS = 4096


class LLMUnavailableError(RuntimeError):
    """The model could not answer; the message is safe to show to the user."""


class LLMEngineManager:
    def __init__(self):
        self.backend = settings.llm_backend.strip().lower()
        if self.backend not in SUPPORTED_BACKENDS:
            raise ValueError(
                f"LLM_BACKEND='{settings.llm_backend}' is invalid, choices: {', '.join(SUPPORTED_BACKENDS)}."
            )
        if self.backend == "ollama":
            self.label, self.model = "Ollama", settings.ollama_model_name
            self.base_url, self.timeout_s = settings.ollama_base_url.rstrip("/"), settings.ollama_timeout_s
            self.url = f"{self.base_url}/api/chat"
            self.headers: Dict[str, str] = {}
        else:
            self.label, self.model = "vLLM", settings.llm_model_name
            self.base_url, self.timeout_s = settings.vllm_base_url.rstrip("/"), settings.llm_timeout_s
            self.url = f"{self.base_url}/chat/completions"
            self.headers = {"Authorization": f"Bearer {settings.vllm_api_key}"}
        logger.info("LLM backend = %s (%s @ %s)", self.backend, self.model, self.base_url)

    # ---- the two protocols ------------------------------------------------------------------------------------
    def _payload(self, messages: List[Dict[str, str]], temperature: float, max_tokens: Optional[int],
                 stream: bool = False, schema: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if self.backend == "ollama":
            options: Dict[str, Any] = {"temperature": temperature, "num_ctx": settings.ollama_num_ctx}
            if max_tokens is not None:
                options["num_predict"] = max_tokens
            payload: Dict[str, Any] = {"model": self.model, "messages": messages, "stream": stream,
                                       "options": options}
            if stream:
                payload["keep_alive"] = "30m"
            if schema is not None:
                payload["format"] = schema
            return payload
        payload = {"model": self.model, "messages": messages, "stream": stream, "temperature": temperature}
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if schema is not None:
            payload["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}}
        return payload

    def _chat(self, messages: List[Dict[str, str]], temperature: float, max_tokens: Optional[int] = None,
              schema: Optional[Dict[str, Any]] = None) -> str:
        response = httpx.post(self.url, json=self._payload(messages, temperature, max_tokens, schema=schema),
                              headers=self.headers, timeout=self.timeout_s)
        response.raise_for_status()
        data = response.json()
        message = data["message"] if self.backend == "ollama" else data["choices"][0]["message"]
        return message["content"] or ""

    def _read_line(self, line: str) -> Optional[Dict[str, Any]]:
        """One streamed line -> {"token"} / {"done"} / {"error"}, or None for a line without content."""
        if self.backend == "ollama":
            data = json.loads(line)
            if data.get("error"):  # reported inside the stream (the HTTP status is still 200)
                return {"error": str(data["error"])}
            if data.get("done"):
                return {"done": True, "eval_count": data.get("eval_count"),
                        "eval_duration": data.get("eval_duration"),
                        "prompt_eval_duration": data.get("prompt_eval_duration")}
            token = data.get("message", {}).get("content", "")
            return {"token": token} if token else None
        if not line.startswith("data:"):
            return None
        body = line[5:].strip()
        if body == "[DONE]":
            return {"done": True}
        data = json.loads(body)
        if data.get("error"):
            error = data["error"]
            return {"error": str(error.get("message") if isinstance(error, dict) else error)}
        choices = data.get("choices") or [{}]
        token = (choices[0].get("delta") or {}).get("content")
        return {"token": token} if token else None

    def _error_message(self, exc: Exception) -> str:
        if isinstance(exc, httpx.ConnectError):
            return (f"Error connecting to {self.label} at {self.base_url}. "
                    f"Please check if {self.label} is running on the server.")
        if isinstance(exc, httpx.TimeoutException):
            return f"{self.label} is responding too slowly (timeout). Try a smaller model or increase the timeout."
        if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 404:
            hint = f" Please run: ollama pull {self.model}" if self.backend == "ollama" else ""
            return f"Do not have model '{self.model}' in {self.label}.{hint}"
        return "An error occurred during model inference."

    # ---- used by the services ---------------------------------------------------------------------------------
    def stream_rag_response(self, prompt, system_prompt, temperature=0.2, max_tokens=512) -> Iterator[Dict]:
        """Yield ``{"token": str}`` continuously, ending with ``{"done": True, ...}``.

        An error BEFORE any token becomes ``{"error": "<message>"}`` (followed by a return), so the caller can
        report a real error instead of treating it as the answer. A mid-stream error is raised.

        This generator holds the HTTP connection to the model; ``close()`` it when stopping early (see
        ``asa_common.streaming.aiter_blocking``) so the model stops generating.
        """
        messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": prompt}]
        produced_any = False
        try:
            with httpx.stream("POST", self.url, json=self._payload(messages, temperature, max_tokens, stream=True),
                              headers=self.headers, timeout=self.timeout_s) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    event = self._read_line(line) if line else None
                    if event is None:
                        continue
                    if "error" in event:
                        if produced_any:
                            raise RuntimeError(f"{self.label} error: {event['error']}")
                        yield {"error": f"{self.label} error: {event['error']}"}
                        return
                    produced_any = produced_any or "token" in event
                    yield event
                    if "done" in event:
                        return
        except Exception as exc:
            if produced_any:
                raise  # The answer stream has already started -> let the caller report the error.
            logger.error("Error with %s when streaming: %s", self.label, exc)
            yield {"error": self._error_message(exc)}

    def generate_rag_response(self, prompt: str, system_prompt: str, temperature: float = 0.2,
                              max_tokens: int = 512) -> str:
        """Like ``generate_rag_response_strict`` but errors are returned as a friendly string."""
        try:
            return self.generate_rag_response_strict(prompt, system_prompt, temperature, max_tokens)
        except LLMUnavailableError as exc:
            return str(exc)

    def generate_rag_response_strict(self, prompt: str, system_prompt: str, temperature: float = 0.2,
                                     max_tokens: int = 512) -> str:
        """Generate the answer; raise ``LLMUnavailableError`` (with a friendly message) on failure."""
        messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": prompt}]
        try:
            return self._chat(messages, temperature, max_tokens=max_tokens).strip()
        except Exception as e:
            logger.error("Error with %s when generating: %s", self.label, e)
            raise LLMUnavailableError(self._error_message(e)) from e

    def generate_structured_output(self, prompt: str, schema_class: type[BaseModel],
                                   temperature: float = 0.1) -> Dict[str, Any]:
        """JSON that matches ``schema_class``. The server constrains the output to the schema, and the result is
        validated again (small models can still return wrong content)."""
        schema = schema_class.model_json_schema()
        grounded_prompt = (f"{prompt}\n\nReturn only valid JSON that matches this schema:\n"
                           f"{json.dumps(schema, ensure_ascii=False)}")
        try:
            content = self._chat([{"role": "user", "content": grounded_prompt}], temperature,
                                 max_tokens=STRUCTURED_MAX_TOKENS, schema=schema)
        except Exception as e:
            logger.error("Error with %s when generating structured output: %s", self.label, e)
            raise RuntimeError(self._error_message(e)) from e
        try:
            return schema_class.model_validate_json(content).model_dump()
        except ValidationError as e:
            logger.error("%s returned JSON that does not match the schema: %s", self.label, e)
            raise ValueError("The model generated JSON does not match the expected structure.") from e


class _LazyEngine:
    """Built on first use: a service reads its settings before the engine does."""

    def __getattr__(self, name: str) -> Any:
        engine = LLMEngineManager()
        for key in ("backend", "stream_rag_response", "generate_rag_response", "generate_rag_response_strict",
                    "generate_structured_output"):
            self.__dict__.setdefault(key, getattr(engine, key))
        return self.__dict__[name] if name in self.__dict__ else getattr(engine, name)


# Shared by all callers in the process.
llm_engine: Any = _LazyEngine()
