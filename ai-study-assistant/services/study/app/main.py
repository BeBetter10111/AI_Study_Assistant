"""Study service: documents, chat, conversations, quizzes, exams, the lecturer's question bank, speaking practice."""
import logging
from pathlib import Path

from asa_common.llm_engine import llm_engine
from asa_common.schema import ensure_schema
from asa_common.service import create_app
from fastapi.concurrency import run_in_threadpool

from app.api import internal
from app.api.endpoints import chat, conversations, documents, exams, lecturer, quiz, speech
from app.config import settings
from app.core import conversation_store
from app.core import database as coredb
from app.document_index.catalog import dispatch_forever
from app.events import consumer, relay

logger = logging.getLogger(__name__)
MB = 1024 * 1024


async def startup() -> None:
    if not settings.index_service_token:
        raise RuntimeError("Set INDEX_SERVICE_TOKEN: documents are indexed and searched by the document index service")
    await ensure_schema(coredb.engine, Path(__file__).resolve().parents[1] / "migrations")
    # Old empty conversations (created by opening "New chat" without sending a message).
    try:
        async with coredb.async_session() as session:
            removed = await conversation_store.purge_stale_empty(session, settings.empty_conversation_ttl_s)
            await session.commit()
        if removed:
            logger.info("Removed %d stale empty conversation(s).", removed)
    except Exception:  # noqa: BLE001 - must not stop the service
        logger.warning("Could not purge stale empty conversations", exc_info=True)


async def warm_up() -> None:
    """Have the LLM server load the model before the first question."""
    try:
        await run_in_threadpool(llm_engine.generate_rag_response, "hi", "Reply with one word.", max_tokens=1)
    except Exception:  # noqa: BLE001
        logger.warning("Warm-up failed, continuing without it", exc_info=True)


app = create_app(
    "study", engine=lambda: coredb.engine, startup=startup,
    background=[dispatch_forever, relay.forever, consumer.forever, warm_up],
    upload_limits=[
        (r"/api/documents/upload", documents.MAX_UPLOAD_SIZE_BYTES + MB),      # +1 MB for multipart overhead
        (r"/api/speech/(?:transcribe|practice)", settings.stt_max_audio_mb * MB + MB),
    ],
)
app.include_router(documents.router, prefix="/api/documents", tags=["documents"])
app.include_router(chat.router, prefix="/api/chat", tags=["chat"])
app.include_router(conversations.router, prefix="/api/conversations", tags=["conversations"])
app.include_router(quiz.router, prefix="/api/quiz", tags=["quiz"])
app.include_router(exams.router, prefix="/api/exams", tags=["exams"])
app.include_router(lecturer.router, prefix="/api/lecturer", tags=["lecturer"])
app.include_router(speech.router, prefix="/api/speech", tags=["speech"])
app.include_router(internal.router, prefix="/internal/v1", include_in_schema=False)
