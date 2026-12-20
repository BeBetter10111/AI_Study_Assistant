import logging
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db
from app.api.security.rate_limiter import limiter
from app.config import settings
from app.core.concurrency import llm_slot, user_request
from app.core.llm_engine import llm_engine
from app.core.quiz_tokens import issue_quiz_id, verify_quiz_id
from app.document_index import client as index_client
from app.education import SchoolStage, school_stage_for
from app.kids import grade_of
from app.kids.family import family_member_ids
from app.kids.library import managed_library_owner, readable_document_clause, scope_for
from app.kids.prompts import band_for
from app.models.models import Document, QuizAttempt, User
from app.rag.vector_store import vector_store
from app.rl import agent as rl_agent

logger = logging.getLogger(__name__)
router = APIRouter()

# Schemas
class QuizQuestion(BaseModel):
    question: str
    options: List[str] = Field(min_length=2, max_length=8)
    correct_index: int
    explanation: str


class QuizSchema(BaseModel):
    topic: str
    questions: List[QuizQuestion]


class GenerateQuizRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=200)
    num_questions: int = Field(default=10, ge=1, le=50)
    document_id: Optional[str] = None
    # Accepted for older clients. The backend always uses the RL state.
    difficulty: Optional[str] = Field(default=None, pattern=r"^(easy|medium|hard)$")


class GenerateQuizResponse(BaseModel):
    quiz_id: str
    topic: str
    questions: List[QuizQuestion]
    difficulty: str  # Applied difficulty — displayed by the frontend.


class SubmitQuizRequest(BaseModel):
    document_id: Optional[str] = None
    is_correct: bool
    response_time_s: float = Field(ge=0)
    hints_used: int = Field(default=0, ge=0)


class SubmitQuizResponse(BaseModel):
    attempt_id: str
    next_difficulty: str  # Difficulty for the next quiz — displayed by the frontend.


# Difficulty prompt fragments
_DIFFICULTY_INSTRUCTION: dict[str, str] = {
    "easy": (
        "The questions should be straightforward and test basic recall. "
        "Use simple language. Avoid trick questions or advanced analysis."
    ),
    "medium": (
        "The questions should require understanding, not just memorisation. "
        "Include some application and analysis questions alongside recall."
    ),
    "hard": (
        "The questions should be challenging: focus on deep understanding, "
        "critical thinking, edge cases, and synthesis across concepts. "
        "Avoid purely factual recall questions."
    ),
}


# Endpoints
@router.post("/generate", response_model=GenerateQuizResponse)
@limiter.limit("20/minute")
async def generate_quiz(
    request: Request,
    payload: GenerateQuizRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Generate a question set at a difficulty that fits the user's current level."""
    # Limit the number of concurrent resource-intensive requests per user (see app/core/concurrency.py).
    with user_request(str(current_user.id)):
        return await _generate_quiz(payload, db, current_user)


async def _generate_quiz(payload: GenerateQuizRequest, db: AsyncSession, current_user: User):
    # 1) Get the user's difficulty from the RL state (backend-authoritative)
    rl_difficulty = await rl_agent.get_current_difficulty(
        user_id=str(current_user.id), db=db
    )
    # If the client suggests a difficulty and the user has no history (index=0, default easy),
    # prioritize the RL state — do not let the client override it and game the difficulty.
    difficulty = rl_difficulty
    family_ids = [str(i) for i in await family_member_ids(db, current_user)]   # personal documents shared in the family
    # Nothing below touches the DB, and the LLM call can take minutes on a CPU-only machine: return the connection
    # to the pool now instead of holding an open transaction (a Postgres restart meanwhile would turn into a 500).
    await db.close()

    # 2) Get context from the vector store — scoped to the authenticated user's documents
    #    Use a thread pool to avoid blocking the event loop with embedding/Qdrant/re-ranker work (see chat.py).
    if index_client.scoped_reads_enabled():
        hits = await index_client.search(
            current_user.id, payload.topic, settings.quiz_context_chunks, payload.document_id,
        )
    else:
        hits = await run_in_threadpool(
            vector_store.search_similar_chunks,
            query=payload.topic, limit=max(1, settings.quiz_context_chunks),
            document_id=payload.document_id, owner_id=family_ids, library=scope_for(current_user),
            managed_library_owner=managed_library_owner(current_user),
        )
    if not hits:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "No content related to this topic was found. "
                "Please upload relevant documents before creating a quiz."
            ),
        )

    context = "\n\n".join(hit["content"] for hit in hits)
    difficulty_instruction = _DIFFICULTY_INSTRUCTION[difficulty]
    grade = grade_of(current_user)
    stage = school_stage_for(grade)
    audience = ""
    if grade is not None and stage in (SchoolStage.LOWER_SECONDARY, SchoolStage.UPPER_SECONDARY):
        audience = (
            f"Write for a student in grade {grade}. Match the language of the topic and use the textbook's terminology.\n"
            f"{band_for(grade).style}\n"
        )

    prompt = (
        f"Based on the following context, please create {payload.num_questions} "
        f"multiple-choice questions about the topic: '{payload.topic}'.\n\n"
        f"Difficulty level: {difficulty.upper()}\n"
        f"{difficulty_instruction}\n\n"
        f"{audience}"
        f"Each question must have at least 2 options, with only 1 correct answer "
        f"(the correct_index is a 0-based index in the options array), along with "
        f"a brief explanation.\n\n"
        f"Context:\n{context}"
    )

    try:
        with llm_slot():  # No slot available => 429 "busy" (HTTPException passes through the `except Exception` below).
            result = await run_in_threadpool(
                llm_engine.generate_structured_output, prompt=prompt, schema_class=QuizSchema
            )
    except HTTPException:
        raise
    except (RuntimeError, ValueError) as exc:
        # llm_engine raises these with a user-facing reason (Ollama down, timeout, missing model, bad JSON).
        logger.error("Error generating quiz: %s", exc)
        timed_out = "too slowly" in str(exc)
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT if timed_out else status.HTTP_502_BAD_GATEWAY,
            detail=f"Could not generate questions: {exc}",
        ) from exc
    except Exception as exc:
        logger.error("Error generating quiz: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not generate questions from the language model.",
        ) from exc

    questions = result.get("questions") or []
    if not questions:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The language model did not return valid questions.",
        )

    valid_questions = [
        q for q in questions if 0 <= q.get("correct_index", -1) < len(q.get("options", []))
    ]
    if not valid_questions:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="No valid questions were generated.",
        )

    return GenerateQuizResponse(
        quiz_id=issue_quiz_id(str(current_user.id), len(valid_questions)),
        topic=result.get("topic", payload.topic),
        questions=valid_questions,
        difficulty=difficulty,
    )


@router.post("/{quiz_id}/submit", response_model=SubmitQuizResponse)
@limiter.limit("60/minute")
async def submit_quiz_result(
    request: Request,
    quiz_id: str,
    payload: SubmitQuizRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Submit the result for one question, update the RL state and return the next difficulty."""
    try:
        quiz_uuid = uuid.UUID(quiz_id)
        document_uuid = uuid.UUID(payload.document_id) if payload.document_id else None
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid quiz_id or document_id.",
        ) from exc

    allowed = verify_quiz_id(str(current_user.id), quiz_uuid)
    if allowed is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid quiz_id.")
    submitted = (await db.execute(
        select(func.count(QuizAttempt.id)).where(
            QuizAttempt.user_id == current_user.id, QuizAttempt.quiz_id == quiz_uuid
        )
    )).scalar_one()
    if submitted >= allowed:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="All results for this quiz have already been submitted.")

    # document_id must refer to this user's document. Previously, an unknown ID violated the Postgres foreign key
    # -> HTTP 500, and could associate an attempt with another user's document.
    if document_uuid is not None:
        owned = await db.execute(
            select(Document.id).where(
                Document.id == document_uuid,
                readable_document_clause(current_user, await family_member_ids(db, current_user)),
            )
        )
        if owned.scalar_one_or_none() is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Document not found."
            )

    # Save the attempt to the DB
    attempt = QuizAttempt(
        user_id=current_user.id,
        document_id=document_uuid,
        quiz_id=quiz_uuid,
        is_correct=payload.is_correct,
        response_time_s=payload.response_time_s,
        hints_used=payload.hints_used,
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)

    # Update the RL state (async, persistent)
    next_difficulty = await rl_agent.update_state(
        user_id=str(current_user.id),
        quiz_result={
            "is_correct": payload.is_correct,
            "response_time_s": payload.response_time_s,
            "hints_used": payload.hints_used,
        },
        db=db,
        grade=grade_of(current_user),   # school learners: no speed term, level moves on a window of answers
    )

    return SubmitQuizResponse(
        attempt_id=str(attempt.id),
        next_difficulty=next_difficulty,
    )
