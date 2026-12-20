"""Utilities for SSE streaming.

Two problems with the old approach (``iterate_in_threadpool`` + bare ``run_in_threadpool``):

1. **Disconnecting does not stop the LLM.** When the user closes the tab / clicks "Stop", Starlette cancels the generator
   of the response, but the SYNCHRONOUS token generator (holding the HTTP connection to Ollama) is never closed =>
   Ollama keeps generating the whole answer, wasting GPU/CPU on an answer nobody reads.
   ``aiter_blocking`` closes the generator as soon as the loop is cancelled (after the currently running ``next()`` finishes).

2. **Silence for too long.** The first model load or a long prompt can take > 60 seconds before the first token;
   nginx / proxies / browsers often cut idle connections. ``HEARTBEAT`` lets us send periodic SSE comments.
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import aclosing
from dataclasses import dataclass
from typing import Any, AsyncIterator, Callable, Iterator, Optional

import anyio.to_thread
from starlette.concurrency import run_in_threadpool

logger = logging.getLogger(__name__)

# An SSE comment line: EventSource/parsers ignore it, but it keeps the connection alive.
SSE_KEEPALIVE = ": keep-alive\n\n"


class _Heartbeat:
    def __repr__(self) -> str:  # pragma: no cover
        return "HEARTBEAT"


HEARTBEAT = _Heartbeat()


@dataclass
class Done:
    """Final result of ``run_with_heartbeat``."""

    value: Any


def _close_quietly(gen: Iterator) -> None:
    try:
        gen.close()
    except Exception:  # noqa: BLE001 - Cleanup must not raise an error.
        logger.debug("Closing blocking generator failed", exc_info=True)


async def aiter_blocking(gen: Iterator, heartbeat_s: Optional[float] = None) -> AsyncIterator[Any]:
    """Iterate a SYNCHRONOUS generator (which may block for a long time) from async code.

    * Each ``next()`` runs in a thread pool so it does not block the event loop.
    * If the loop is cancelled, stopped early, or errors, the generator is ``close()``d => ``with httpx.stream(...)``
      inside it exits and the connection to Ollama is closed.
    * If ``heartbeat_s`` is set, yield ``HEARTBEAT`` every ``heartbeat_s`` seconds while waiting for the next item.
    """
    end = object()
    pending: Optional[asyncio.Future] = None
    try:
        while True:
            pending = asyncio.ensure_future(anyio.to_thread.run_sync(next, gen, end))
            while True:
                done, _ = await asyncio.wait({pending}, timeout=heartbeat_s)
                if done:
                    break
                yield HEARTBEAT
            item = pending.result()
            pending = None
            if item is end:
                return
            yield item
    finally:
        if pending is not None and not pending.done():
            # A next() call is still running in a thread (it cannot be cancelled mid-call):
            # close the generator as soon as it finishes, since closing a running generator raises an error.
            pending.add_done_callback(lambda _fut: _close_quietly(gen))
        else:
            _close_quietly(gen)


async def run_with_heartbeat(
    func: Callable[..., Any], *args: Any, interval: Optional[float] = None, **kwargs: Any
) -> AsyncIterator[Any]:
    """Run ``func`` (synchronous, heavy) in the thread pool; while waiting, periodically yield ``HEARTBEAT``,
    and finally yield ``Done(value)`` (or re-raise ``func``'s exception)."""
    async with aclosing(heartbeat_for(run_in_threadpool(func, *args, **kwargs), interval=interval)) as ticks:
        async for tick in ticks:
            yield tick


async def heartbeat_for(operation, *, interval: Optional[float] = None) -> AsyncIterator[Any]:
    task = asyncio.ensure_future(operation)
    try:
        while True:
            done, _ = await asyncio.wait({task}, timeout=interval)
            if done:
                break
            yield HEARTBEAT
        yield Done(task.result())
    finally:
        if not task.done():
            task.cancel()
