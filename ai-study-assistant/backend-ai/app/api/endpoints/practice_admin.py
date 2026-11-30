"""Phòng luyện code — API cho quản trị viên (role Admin).

    GET   /problems?status=draft          danh sách đề (mọi trạng thái)
    GET   /problems/{id}                  toàn bộ đề: lời giải mẫu, generator, test, nhận xét của pipeline
    PATCH /problems/{id}                  sửa nội dung / độ khó / giới hạn; duyệt (published) hoặc loại (rejected)
    POST  /problems/import                nhập đề từ JSON (đáp án được sinh bằng cách chạy lời giải mẫu)
    POST  /generate                       tạo job soạn đề bằng pipeline multi-agent
    GET   /jobs                           các job gần đây và nhật ký từng agent
"""

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db, require_admin
from app.config import settings
from app.models.models import Problem, ProblemGenerationJob, ProblemTest, Submission, User, UserProblemSolve
from app.practice.authoring import jobs as authoring_jobs
from app.practice.judge_client import JudgeUnavailable, get_judge_client
from app.practice.problem_io import ProblemSpecError, materialize, save_problem

router = APIRouter()


def _loads(raw: Optional[str]) -> Any:
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def _uuid(raw: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid id.") from exc


@router.get("/problems")
async def list_all(status_filter: Optional[str] = Query(default=None, alias="status",
                                                         pattern=r"^(draft|published|rejected)$"),
                   db: AsyncSession = Depends(get_db), _admin: User = Depends(require_admin)):
    query = select(Problem)
    if status_filter:
        query = query.where(Problem.status == status_filter)
    problems = (await db.execute(query.order_by(Problem.created_at.desc()))).scalars().all()
    test_counts = dict((await db.execute(
        select(ProblemTest.problem_id, func.count()).group_by(ProblemTest.problem_id))).all())
    sub_counts = dict((await db.execute(
        select(Submission.problem_id, func.count()).group_by(Submission.problem_id))).all())
    solver_counts = dict((await db.execute(
        select(UserProblemSolve.problem_id, func.count()).group_by(UserProblemSolve.problem_id))).all())
    out = []
    for p in problems:
        review = _loads(p.review_json) or {}
        reviewer = review.get("reviewer") or {}
        out.append({
            "id": str(p.id), "slug": p.slug, "title": p.title, "difficulty": p.difficulty, "status": p.status,
            "source": p.source, "topics": [t for t in (p.topics or "").split(",") if t],
            "tests": int(test_counts.get(p.id, 0)), "submissions": int(sub_counts.get(p.id, 0)),
            "solvers": int(solver_counts.get(p.id, 0)),
            "review": {"approve": reviewer.get("approve"), "clarity": reviewer.get("clarity"),
                       "agreement": review.get("agreement")} if review else None,
            "created_at": p.created_at.isoformat() if p.created_at else None,
        })
    return out


@router.get("/problems/{problem_id}")
async def get_full(problem_id: str, db: AsyncSession = Depends(get_db), _admin: User = Depends(require_admin)):
    problem = await db.get(Problem, _uuid(problem_id))
    if problem is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Problem not found.")
    tests = (await db.execute(
        select(ProblemTest).where(ProblemTest.problem_id == problem.id).order_by(ProblemTest.idx))).scalars().all()
    return {
        "id": str(problem.id), "slug": problem.slug, "title": problem.title, "difficulty": problem.difficulty,
        "status": problem.status, "source": problem.source,
        "topics": [t for t in (problem.topics or "").split(",") if t],
        "statement_md": problem.statement_md, "input_format": problem.input_format,
        "output_format": problem.output_format, "constraints_md": problem.constraints_md,
        "time_limit_ms": problem.time_limit_ms, "memory_mb": problem.memory_mb, "checker": problem.checker,
        "reference_solution": problem.reference_solution, "generator_code": problem.generator_code,
        "review": _loads(problem.review_json),
        "tests": [{"idx": t.idx, "tag": t.tag, "is_sample": t.is_sample, "input": t.input[:4000],
                   "expected": t.expected_output[:4000], "input_chars": len(t.input)} for t in tests],
    }


class ProblemPatch(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    statement_md: Optional[str] = Field(default=None, min_length=1)
    input_format: Optional[str] = None
    output_format: Optional[str] = None
    constraints_md: Optional[str] = None
    difficulty: Optional[str] = Field(default=None, pattern=r"^(easy|medium|hard)$")
    topics: Optional[List[str]] = Field(default=None, max_length=8)
    time_limit_ms: Optional[int] = Field(default=None, ge=100, le=10000)
    memory_mb: Optional[int] = Field(default=None, ge=32, le=1024)
    status: Optional[str] = Field(default=None, pattern=r"^(draft|published|rejected)$")


@router.patch("/problems/{problem_id}")
async def update_problem(problem_id: str, payload: ProblemPatch, db: AsyncSession = Depends(get_db),
                         _admin: User = Depends(require_admin)):
    problem = await db.get(Problem, _uuid(problem_id))
    if problem is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Problem not found.")
    changes = payload.model_dump(exclude_unset=True)
    if "topics" in changes:
        changes["topics"] = ",".join(t.strip().lower() for t in changes["topics"] if t.strip())[:255]
    if changes.get("status") == "published":
        count = (await db.execute(
            select(func.count()).select_from(ProblemTest).where(ProblemTest.problem_id == problem.id))).scalar()
        if not count:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A problem needs tests before publishing.")
        if problem.published_at is None:
            problem.published_at = datetime.now(timezone.utc)
    for key, value in changes.items():
        setattr(problem, key, value)
    await db.commit()
    return {"id": str(problem.id), "status": problem.status}


@router.post("/problems/import", status_code=status.HTTP_201_CREATED)
async def import_problem(spec: Dict[str, Any], publish: bool = Query(default=False),
                         db: AsyncSession = Depends(get_db), admin: User = Depends(require_admin)):
    """Nhập một đề viết tay (định dạng như ``problems/*.json``). Chạy lời giải mẫu trong sandbox để sinh đáp án."""
    try:
        materialized = await run_in_threadpool(materialize, get_judge_client(), spec)
    except ProblemSpecError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except JudgeUnavailable as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    def _save(session):
        problem = save_problem(session, spec, materialized, status="published" if publish else "draft",
                               source="manual", created_by=admin.id,
                               review={"warnings": materialized.warnings, "imported": True})
        return str(problem.id)

    problem_id = await db.run_sync(_save)
    await db.commit()
    return {"id": problem_id, "tests": len(materialized.tests), "warnings": materialized.warnings}


class GenerateRequest(BaseModel):
    topic: str = Field(min_length=2, max_length=200)
    difficulty: str = Field(pattern=r"^(easy|medium|hard)$")
    count: int = Field(default=1, ge=1)


@router.post("/generate", status_code=status.HTTP_202_ACCEPTED)
async def generate(payload: GenerateRequest, db: AsyncSession = Depends(get_db),
                   admin: User = Depends(require_admin)):
    if payload.count > settings.authoring_max_jobs_per_request:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"At most {settings.authoring_max_jobs_per_request} problems per request.")
    created = []
    for _ in range(payload.count):
        job = ProblemGenerationJob(requested_by=admin.id, topic=payload.topic.strip(), difficulty=payload.difficulty)
        db.add(job)
        created.append(job)
    await db.commit()
    for job in created:
        authoring_jobs.submit(job.id)
    return {"jobs": [str(j.id) for j in created]}


@router.get("/jobs")
async def list_jobs(db: AsyncSession = Depends(get_db), _admin: User = Depends(require_admin)):
    rows = (await db.execute(
        select(ProblemGenerationJob).order_by(ProblemGenerationJob.created_at.desc()).limit(50))).scalars().all()
    return [{
        "id": str(j.id), "topic": j.topic, "difficulty": j.difficulty, "status": j.status,
        "problem_id": str(j.problem_id) if j.problem_id else None, "error": j.error,
        "log": _loads(j.log_json) or [],
        "created_at": j.created_at.isoformat() if j.created_at else None,
        "finished_at": j.finished_at.isoformat() if j.finished_at else None,
    } for j in rows]
