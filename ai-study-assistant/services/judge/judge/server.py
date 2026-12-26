"""HTTP API of the judge — runs in the ``judge`` container (see ``services/judge/Dockerfile``).

    POST /v1/execute   (header X-Judge-Token)
        {"language": "python", "source": "...", "tests": [{"id": "1", "input": "..."}],
         "time_limit_ms": 1000, "memory_mb": 256, "output_limit_kb": 1024, "stop_on_first_failure": false}
     -> {"compile": {"ok", "message", "line"}, "results": [{"id", "status", "stdout", "stderr", "time_ms", ...}]}
    GET /health

Configuration via environment variables:
    JUDGE_TOKEN          required (unless JUDGE_ALLOW_UNSAFE=true) — compared in constant time.
    JUDGE_RUNNER         nsjail (default) | subprocess (dev ONLY: no isolation).
    JUDGE_ALLOW_UNSAFE   true to allow the subprocess runner / no token.
    JUDGE_MAX_PARALLEL   number of jobs running concurrently (default = number of CPUs).
    JUDGE_NSJAIL_PATH, JUDGE_SANDBOX_UID, JUDGE_WORK_DIR.
"""
from __future__ import annotations

import hmac
import logging
import os
import threading
from typing import List, Optional

from fastapi import FastAPI, Header, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from judge.runner import NsjailRunner, RequestError, execute, make_runner

logger = logging.getLogger("judge")
logging.basicConfig(level=os.getenv("JUDGE_LOG_LEVEL", "INFO"))


def _env_bool(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in ("1", "true", "yes", "on")


TOKEN = os.getenv("JUDGE_TOKEN", "")
ALLOW_UNSAFE = _env_bool("JUDGE_ALLOW_UNSAFE")
RUNNER_KIND = os.getenv("JUDGE_RUNNER", "nsjail")
WORK_DIR = os.getenv("JUDGE_WORK_DIR") or None
MAX_PARALLEL = int(os.getenv("JUDGE_MAX_PARALLEL", "0") or 0) or (os.cpu_count() or 2)


def _build_runner():
    if RUNNER_KIND == "nsjail":
        return NsjailRunner(
            nsjail_path=os.getenv("JUDGE_NSJAIL_PATH", "/usr/local/bin/nsjail"),
            sandbox_uid=int(os.getenv("JUDGE_SANDBOX_UID", "99999")),
        )
    if not ALLOW_UNSAFE:
        raise RuntimeError(
            f"JUDGE_RUNNER={RUNNER_KIND} does not isolate untrusted code; set JUDGE_ALLOW_UNSAFE=true for local dev only."
        )
    return make_runner(RUNNER_KIND)


if not TOKEN and not ALLOW_UNSAFE:
    raise RuntimeError("JUDGE_TOKEN is required (the judge executes arbitrary code on request).")

runner = _build_runner()
_slots = threading.BoundedSemaphore(MAX_PARALLEL)

app = FastAPI(title="Practice Judge", version="1.0.0", docs_url=None, redoc_url=None)


class TestInput(BaseModel):
    id: str = Field(max_length=64)
    input: str = ""


class ExecuteRequest(BaseModel):
    language: str = "python"
    source: str
    tests: List[TestInput]
    time_limit_ms: int = 1000
    memory_mb: int = 256
    output_limit_kb: int = Field(default=1024, ge=1, le=16 * 1024)
    stop_on_first_failure: bool = False


def _check_token(token: Optional[str]) -> None:
    if not TOKEN:
        return
    if not token or not hmac.compare_digest(token.encode(), TOKEN.encode()):
        raise HTTPException(status_code=401, detail="invalid judge token")


def _execute_blocking(req: ExecuteRequest) -> dict:
    with _slots:
        return execute(
            language=req.language,
            source=req.source,
            tests=[t.model_dump() for t in req.tests],
            time_limit_ms=req.time_limit_ms,
            memory_mb=req.memory_mb,
            output_limit_kb=req.output_limit_kb,
            stop_on_first_failure=req.stop_on_first_failure,
            runner=runner,
            work_dir=WORK_DIR,
        )


@app.post("/v1/execute")
async def execute_endpoint(req: ExecuteRequest, x_judge_token: Optional[str] = Header(default=None)):
    _check_token(x_judge_token)
    try:
        return await run_in_threadpool(_execute_blocking, req)
    except RequestError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/health")
async def health():
    return {"status": "ok", "runner": runner.name, "max_parallel": MAX_PARALLEL}
