"""Client that calls the judge. In production the backend NEVER runs untrusted code in its own process.

* ``HttpJudgeClient`` — calls the ``judge`` container (nsjail) over the internal ``judge_net`` network.
* ``LocalJudgeClient`` — runs with ``judge.runner.SubprocessRunner`` (rlimit only, NO isolation). Used for tests
  and quick tries on a dev machine; refused when ``APP_ENV=production``.
"""
from __future__ import annotations

import logging
from typing import Dict, List, Optional, Protocol

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


class JudgeUnavailable(RuntimeError):
    """The judge did not respond / system error — NOT the submission's fault."""


class JudgeClient(Protocol):
    def execute(
        self,
        *,
        source: str,
        tests: List[Dict[str, str]],
        time_limit_ms: int,
        memory_mb: int,
        language: str = "python",
        output_limit_kb: int = 1024,
        stop_on_first_failure: bool = False,
    ) -> Dict: ...


class HttpJudgeClient:
    def __init__(self, base_url: str, token: str, timeout_s: float):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout_s = timeout_s

    def execute(self, *, source, tests, time_limit_ms, memory_mb, language="python", output_limit_kb=1024,
                stop_on_first_failure=False) -> Dict:
        payload = {
            "language": language, "source": source, "tests": tests, "time_limit_ms": time_limit_ms,
            "memory_mb": memory_mb, "output_limit_kb": output_limit_kb,
            "stop_on_first_failure": stop_on_first_failure,
        }
        try:
            response = httpx.post(
                f"{self.base_url}/v1/execute", json=payload, timeout=self.timeout_s,
                headers={"X-Judge-Token": self.token},
            )
        except httpx.HTTPError as exc:
            raise JudgeUnavailable(f"Cannot reach the judge at {self.base_url}: {exc}") from exc
        if response.status_code == 400:
            raise ValueError(response.json().get("detail", "invalid judge request"))
        if response.status_code != 200:
            raise JudgeUnavailable(f"Judge returned HTTP {response.status_code}")
        return response.json()


class LocalJudgeClient:
    def __init__(self):
        from judge.runner import SubprocessRunner

        self.runner = SubprocessRunner()

    def execute(self, *, source, tests, time_limit_ms, memory_mb, language="python", output_limit_kb=1024,
                stop_on_first_failure=False) -> Dict:
        from judge.runner import RequestError, execute

        try:
            return execute(
                language=language, source=source, tests=tests, time_limit_ms=time_limit_ms,
                memory_mb=memory_mb, output_limit_kb=output_limit_kb,
                stop_on_first_failure=stop_on_first_failure, runner=self.runner,
            )
        except RequestError as exc:
            raise ValueError(str(exc)) from exc


_client: Optional[JudgeClient] = None


def get_judge_client() -> JudgeClient:
    global _client
    if _client is None:
        mode = settings.judge_mode.strip().lower()
        if mode == "local":
            if settings.app_env.strip().lower() == "production":
                raise RuntimeError("JUDGE_MODE=local runs untrusted code without isolation; not allowed in production.")
            logger.warning("JUDGE_MODE=local: submissions run WITHOUT sandbox isolation (dev/test only).")
            _client = LocalJudgeClient()
        elif mode == "http":
            _client = HttpJudgeClient(settings.judge_url, settings.judge_token, settings.judge_timeout_s)
        else:
            raise ValueError(f"JUDGE_MODE='{settings.judge_mode}' is invalid (http | local)")
    return _client


def set_judge_client(client: Optional[JudgeClient]) -> None:
    """Lets tests replace the client (or reset to the default with ``None``)."""
    global _client
    _client = client
