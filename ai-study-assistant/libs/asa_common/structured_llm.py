"""LLM calls that return validated JSON, for background jobs: each call waits for a free LLM slot."""
import time
from typing import Callable, Dict, Type

from pydantic import BaseModel

from asa_common.concurrency import gate
from asa_common.llm_engine import llm_engine

StructuredLLM = Callable[[str, Type[BaseModel], float], Dict]
LLM_SLOT_WAIT_S = 600


def default_llm() -> StructuredLLM:
    def call(prompt, schema, temperature):
        deadline = time.monotonic() + LLM_SLOT_WAIT_S
        lease = gate.try_acquire_llm()
        while lease is None:
            if time.monotonic() > deadline:
                raise RuntimeError("LLM is busy for too long")
            time.sleep(1.0)
            lease = gate.try_acquire_llm()
        try:
            return llm_engine.generate_structured_output(prompt=prompt, schema_class=schema, temperature=temperature)
        finally:
            lease.release()

    return call
