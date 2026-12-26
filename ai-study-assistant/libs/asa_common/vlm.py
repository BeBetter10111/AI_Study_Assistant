"""One question about one image, asked to a vision-language model (Qwen2-VL, Qwen2.5-VL, ...)."""
from __future__ import annotations

import base64
import re
from typing import Optional, Tuple

import httpx

from asa_common.config import settings

_FENCE_RE = re.compile(r"^\s*```(?:markdown|md|latex)?\s*\n(.*?)\n\s*```\s*$", re.DOTALL | re.IGNORECASE)


def clean_markdown(text: str) -> str:
    text = (text or "").strip()
    m = _FENCE_RE.match(text)
    return (m.group(1) if m else text).strip()


class VLMClient:
    def __init__(self, provider: Optional[str] = None, base_url: Optional[str] = None,
                 model: Optional[str] = None, api_key: Optional[str] = None,
                 timeout_s: Optional[float] = None):
        self.provider = (provider or settings.vlm_provider).strip().lower()
        default_url = settings.ollama_base_url if self.provider == "ollama" else "https://api.openai.com"
        self.base_url = (base_url or settings.vlm_base_url or default_url).rstrip("/")
        self.model = model or settings.vlm_model
        self.api_key = api_key or settings.vlm_api_key
        self.timeout_s = timeout_s or settings.vlm_timeout_s

    def _request(self, image_b64: str, prompt: str, mime: str = "image/png",
                 schema: Optional[dict] = None) -> Tuple[str, dict, dict]:
        """(url, json payload, headers) for one image — separated for testing. ``schema``: ask for JSON."""
        if self.provider == "ollama":
            return (
                f"{self.base_url}/api/chat",
                {
                    "model": self.model,
                    "messages": [{"role": "user", "content": prompt, "images": [image_b64]}],
                    "stream": False,
                    "options": {"temperature": 0, "num_ctx": settings.vlm_num_ctx},
                    **({"format": schema} if schema else {}),
                },
                {},
            )
        url = self.base_url if self.base_url.endswith("/v1") else f"{self.base_url}/v1"
        return (
            f"{url}/chat/completions",
            {
                "model": self.model,
                "temperature": 0,
                "messages": [{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_b64}"}},
                    ],
                }],
                **({"response_format": {"type": "json_object"}} if schema else {}),
            },
            {"Authorization": f"Bearer {self.api_key}"},
        )

    def _parse(self, data: dict) -> str:
        if self.provider == "ollama":
            return data.get("message", {}).get("content", "")
        return data["choices"][0]["message"]["content"]

    def ask(self, image: bytes, prompt: str, mime: str = "image/png", schema: Optional[dict] = None) -> str:
        """The model's reply to ``prompt`` about one image."""
        url, payload, headers = self._request(base64.b64encode(image).decode("ascii"), prompt, mime, schema)
        response = httpx.post(url, json=payload, headers=headers, timeout=self.timeout_s)
        response.raise_for_status()
        return clean_markdown(self._parse(response.json()))
