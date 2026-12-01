import json
import logging
import re
from json import JSONDecodeError
from typing import Any, Dict, List, Optional

import httpx
from pydantic import BaseModel, ValidationError

from app.config import settings

logger = logging.getLogger(__name__)

SUPPORTED_BACKENDS = ("vllm", "ollama")
OLLAMA_STRUCTURED_MAX_TOKENS = 4096
SUPPORTED_QUANTIZATIONS = ("awq", "gptq", "fp8")


def _version_tuple(version: Optional[str]) -> Optional[tuple]:
    match = re.match(r"\s*(\d+)\.(\d+)", version or "")
    return (int(match.group(1)), int(match.group(2))) if match else None


def build_speculative_kwargs(
    method: str, tokens: int, ngram_max: int, draft_model: str, vllm_version: Optional[str]
) -> Dict[str, Any]:
    """Pure helper: the vllm.LLM kwargs that enable speculative decoding ({} = disabled / invalid).

    vLLM < 0.7 takes flat kwargs; vLLM >= 0.7 takes a ``speculative_config`` dict. An unknown or
    unparseable version is treated as a recent release (>= 0.7).
    """
    method = (method or "none").strip().lower()
    if method not in ("ngram", "draft"):
        return {}
    draft_model = (draft_model or "").strip()
    if method == "draft" and not draft_model:
        logger.warning("LLM_SPECULATIVE_METHOD=draft but LLM_SPECULATIVE_DRAFT_MODEL is empty; speculation disabled.")
        return {}

    version = _version_tuple(vllm_version)
    if version is not None and version < (0, 7):
        kwargs: Dict[str, Any] = {
            "speculative_model": "[ngram]" if method == "ngram" else draft_model,
            "num_speculative_tokens": tokens,
            "use_v2_block_manager": True,
        }
        if method == "ngram":
            kwargs["ngram_prompt_lookup_max"] = ngram_max
        return kwargs

    config: Dict[str, Any] = {
        "method": "ngram" if method == "ngram" else "draft_model",
        "num_speculative_tokens": tokens,
    }
    if method == "ngram":
        config["prompt_lookup_max"] = ngram_max
    else:
        config["model"] = draft_model
    return {"speculative_config": config}


def _installed_vllm_version() -> Optional[str]:
    try:
        import vllm

        version = getattr(vllm, "__version__", None)
        if version:
            return str(version)
        from importlib.metadata import version as dist_version

        return dist_version("vllm")
    except Exception:
        return None


class LLMUnavailableError(RuntimeError):
    """The LLM could not answer; ``str(exc)`` is a user-friendly message.

    Kept separate from ``generate_rag_response`` (which returns errors as strings so the old API is unchanged) so that
    places that need to know "is this a real answer?" — like the semantic cache — can tell the difference.
    """


class LLMEngineManager:
    """
    Manages the main LLM, with 2 backends selected via LLM_BACKEND:
      - "vllm": vLLM engine on NVIDIA GPUs (the real deployment environment, 4 A16 GPUs),
        forcing the output structure with Outlines for Tool Calling (Quiz).
      - "ollama": calls Ollama over HTTP — used on dev machines without an NVIDIA GPU
        (vLLM cannot run on AMD integrated GPUs / Windows).
    """

    def __init__(self):
        self.backend = settings.llm_backend.strip().lower()
        if self.backend not in SUPPORTED_BACKENDS:
            raise ValueError(
                f"LLM_BACKEND='{settings.llm_backend}' is invalid, choices: {', '.join(SUPPORTED_BACKENDS)}."
            )

        self.llm: Optional[Any] = None
        self.outlines_model = None
        self._sampling_params_cls = None

        if self.backend == "ollama":
            self.ollama_base_url = settings.ollama_base_url.rstrip("/")
            self.ollama_model = settings.ollama_model_name
            logger.info(f"LLM backend = ollama ({self.ollama_model} @ {self.ollama_base_url})")
            if (settings.llm_speculative_method or "none").strip().lower() != "none":
                logger.info("LLM_SPECULATIVE_METHOD is ignored on the Ollama backend (vLLM only).")
            return

        self.model_name = (
            settings.llm_model_name
            if settings.llm_model_name and settings.llm_model_name != "change-me"
            else "Qwen/Qwen2.5-7B-Instruct"
        )

        self.tensor_parallel_size = settings.llm_tensor_parallel_size

        # VRAM usage limit (0.85 = 85% of each GPU's VRAM to avoid OOM)
        self.gpu_memory_utilization = settings.gpu_memory_utilization

        self._init_engine()

    def _init_engine(self):
        try:
            import torch
            from outlines import models
            from vllm import LLM, SamplingParams

            logger.info(f"Loading LLM Model '{self.model_name}' on {self.tensor_parallel_size} GPU...")

            if not torch.cuda.is_available():
                logger.warning("CUDA not available! vLLM requires environment with GPU.")
                return

            llm_kwargs: Dict[str, Any] = dict(
                model=self.model_name,
                tensor_parallel_size=self.tensor_parallel_size,
                gpu_memory_utilization=self.gpu_memory_utilization,
                max_model_len=settings.llm_max_model_len,  # Limit context window for RAG
                trust_remote_code=True,
            )
            quantization = (settings.llm_quantization or "").strip().lower()
            if quantization in SUPPORTED_QUANTIZATIONS:
                llm_kwargs["quantization"] = quantization
            elif quantization:
                logger.warning(f"Ignoring unsupported LLM_QUANTIZATION='{quantization}'.")
            dtype = (settings.llm_dtype or "").strip()
            if dtype and dtype != "auto":
                llm_kwargs["dtype"] = dtype

            speculative = build_speculative_kwargs(
                settings.llm_speculative_method,
                settings.llm_speculative_tokens,
                settings.llm_speculative_ngram_max,
                settings.llm_speculative_draft_model,
                _installed_vllm_version(),
            )
            if speculative:
                try:
                    self.llm = LLM(**llm_kwargs, **speculative)
                    logger.info(f"Speculative decoding enabled: {speculative}")
                except Exception as exc:  # fail-open: serve without speculation rather than not at all
                    logger.error(f"vLLM failed to start with speculative decoding ({exc}); retrying without it.")
                    self.llm = None
            if self.llm is None:
                self.llm = LLM(**llm_kwargs)
            self._sampling_params_cls = SamplingParams

            self.outlines_model = models.vllm(self.llm)
            logger.info("Initialized vLLM Engine successfully.")

        except Exception as e:
            logger.error(f"Error initializing vLLM Engine: {str(e)}")

    def _ollama_chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: Optional[int] = None,
        response_format: Optional[Dict[str, Any]] = None,
    ) -> str:
        options: Dict[str, Any] = {
            "temperature": temperature,
            "num_ctx": settings.ollama_num_ctx,
        }
        if max_tokens is not None:
            options["num_predict"] = max_tokens

        payload: Dict[str, Any] = {
            "model": self.ollama_model,
            "messages": messages,
            "stream": False,
            "options": options,
        }
        if response_format is not None:
            payload["format"] = response_format

        response = httpx.post(
            f"{self.ollama_base_url}/api/chat",
            json=payload,
            timeout=settings.ollama_timeout_s,
        )
        response.raise_for_status()
        return response.json()["message"]["content"]

    def stream_rag_response(self, prompt, system_prompt, temperature=0.2, max_tokens=512):
        """Yield ``{"token": str}`` continuously, ending with ``{"done": True, ...}``.

        An error that happens BEFORE any token is yielded becomes ``{"error": "<message>"}`` (followed by a return) so that
        the upper layer can report a real error instead of treating the error message as the answer. A mid-stream error (already streamed
        partially) is re-raised.

        This generator holds the HTTP connection to Ollama; ``close()`` it when stopping early (see
        ``app.core.streaming.aiter_blocking``) so Ollama stops generating.
        """
        if self.backend != "ollama":
            try:
                text = self.generate_rag_response_strict(prompt, system_prompt, temperature, max_tokens)
            except LLMUnavailableError as exc:
                yield {"error": str(exc)}
                return
            yield {"token": text}
            yield {"done": True}
            return

        payload = {
            "model": self.ollama_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            "stream": True,
            "keep_alive": "30m",
            "options": {
                "temperature": temperature,
                "num_ctx": settings.ollama_num_ctx,
                "num_predict": max_tokens,
            },
        }
        produced_any = False
        try:
            with httpx.stream("POST", f"{self.ollama_base_url}/api/chat", json=payload,
                              timeout=settings.ollama_timeout_s) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line:
                        continue
                    data = json.loads(line)
                    if data.get("error"):  # Ollama reports an error in the stream (HTTP status is still 200).
                        if produced_any:
                            raise RuntimeError(f"Ollama error: {data['error']}")
                        yield {"error": f"Ollama error: {data['error']}"}
                        return
                    if data.get("done"):
                        yield {"done": True,
                               "eval_count": data.get("eval_count"),
                               "eval_duration": data.get("eval_duration"),
                               "prompt_eval_duration": data.get("prompt_eval_duration")}
                        return
                    token = data.get("message", {}).get("content", "")
                    if token:
                        produced_any = True
                        yield {"token": token}
        except Exception as exc:
            if produced_any:
                raise  # The answer stream has already started -> let the caller report the error.
            logger.error(f"Error with Ollama when streaming RAG response: {str(exc)}")
            yield {"error": self._ollama_error_message(exc)}

    def _ollama_error_message(self, exc: Exception) -> str:
        if isinstance(exc, httpx.ConnectError):
            return (
                f"Error connecting to Ollama at {self.ollama_base_url}. "
                "Please check if Ollama is running on the server."
            )
        if isinstance(exc, httpx.TimeoutException):
            return "Ollama is responding too slowly (timeout). Try a smaller model or increase OLLAMA_TIMEOUT_S."
        if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 404:
            return f"Do not have model '{self.ollama_model}' in Ollama. Please run: ollama pull {self.ollama_model}"
        return "An error occurred during model inference."

    def generate_rag_response(
        self,
        prompt: str,
        system_prompt: str,
        temperature: float = 0.2,
        max_tokens: int = 512
    ) -> str:
        """Like ``generate_rag_response_strict`` but errors are returned as a friendly string."""
        try:
            return self.generate_rag_response_strict(prompt, system_prompt, temperature, max_tokens)
        except LLMUnavailableError as exc:
            return str(exc)

    def generate_rag_response_strict(
        self,
        prompt: str,
        system_prompt: str,
        temperature: float = 0.2,
        max_tokens: int = 512
    ) -> str:
        """Generate the answer; raise ``LLMUnavailableError`` (with a friendly message) on failure."""
        if self.backend == "ollama":
            try:
                messages = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt},
                ]
                return self._ollama_chat(messages, temperature, max_tokens=max_tokens).strip()
            except Exception as e:
                logger.error(f"Error with Ollama when generating RAG response: {str(e)}")
                raise LLMUnavailableError(self._ollama_error_message(e)) from e

        if not self.llm:
            raise LLMUnavailableError("AI Engine is not ready (Missing GPU/vLLM).")

        try:
            full_prompt = f"<|im_start|>system\n{system_prompt}<|im_end|>\n<|im_start|>user\n{prompt}<|im_end|>\n<|im_start|>assistant\n"

            sampling_params = self._sampling_params_cls(
                temperature=temperature,
                max_tokens=max_tokens,
                stop=["<|im_end|>", "<|endoftext|>"]
            )

            outputs = self.llm.generate([full_prompt], sampling_params)
            return outputs[0].outputs[0].text.strip()

        except Exception as e:
            logger.error(f"Error generating RAG response: {str(e)}")
            raise LLMUnavailableError("An error occurred during model inference.") from e

    def generate_structured_output(
        self, 
        prompt: str, 
        schema_class: type[BaseModel], 
        temperature: float = 0.1
    ) -> Dict[str, Any]:
        """
        Execute Tool Calling: force the LLM to return 100% valid JSON per the Pydantic Schema.
        vLLM: uses Outlines. Ollama: passes the JSON schema in the `format` parameter,
        then re-validates with Pydantic (small models can still generate wrong content).
        
        :param prompt: Prompt describing the question / test to generate
        :param schema_class: Pydantic class defining the JSON Schema (e.g. Quiz Schema)
        """
        if self.backend == "ollama":
            schema = schema_class.model_json_schema()
            grounded_prompt = (
                f"{prompt}\n\nReturn only valid JSON that matches this schema:\n"
                f"{json.dumps(schema, ensure_ascii=False)}"
            )
            try:
                content = self._ollama_chat(
                    [{"role": "user", "content": grounded_prompt}],
                    temperature,
                    max_tokens=OLLAMA_STRUCTURED_MAX_TOKENS,
                    response_format=schema,
                )
            except Exception as e:
                logger.error(f"Error with Ollama when generating structured output: {str(e)}")
                raise RuntimeError(self._ollama_error_message(e)) from e

            try:
                return schema_class.model_validate_json(content).model_dump()
            except ValidationError as e:
                logger.error(f"Ollama returned JSON that does not match the schema: {str(e)}")
                raise ValueError("The model generated JSON does not match the expected structure.") from e

        if not self.outlines_model:
            raise RuntimeError("vLLM/Outlines Engine has not been initialized successfully.")

        try:
            from outlines import generate

            generator = generate.json(self.outlines_model, schema_class)
            result_model = generator(prompt, temperature=temperature)

            return result_model.model_dump()

        except JSONDecodeError as e:
            logger.error(f"JSON Decode Error when Tool Calling: {str(e)}")
            raise ValueError("Model generated JSON does not match the expected structure.") from e
        except Exception as e:
            logger.error(f"Critical Error when executing Structured Output: {str(e)}")
            raise e


# Singleton instance shared across the application
llm_engine = LLMEngineManager()
