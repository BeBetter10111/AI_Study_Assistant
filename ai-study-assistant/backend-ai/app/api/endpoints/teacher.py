"""Teacher: own class, practice tests (AI or hand-made: blueprint → paper → publish) and class statistics.

Every query is limited to the teacher's own class. AI flow of a test:

1. ``POST /exams`` (mode ai) → the AI proposes a blueprint (matrix + specification are two views of it).
2. The teacher approves it (``…/blueprint/approve``) or rejects it with a note (``…/blueprint/reject``): the AI
   proposes again, at most ``school_ai_blueprint_max_tries`` blueprints in all; after that the teacher writes it
   (``PUT …/blueprint``, starting from the last proposal).
3. ``POST …/paper/generate`` writes the questions of the approved blueprint and checks each one against it.
4. The teacher reviews / edits (``PUT …/paper``) and publishes when every check passes.

A pupil can also do a test on paper: ``…/papers`` lists the photographed sheets, and the teacher confirms the answers
read from the photos (``app.school.photo``) before they are graded.
"""
import json
import secrets
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db, require_teacher
from app.api.endpoints.school_admin import class_out
from app.api.exam_papers import receive
from app.api.security.rate_limiter import limiter
from app.config import settings
from app.kids import elo, reading, skill_report
from app.models.models import ClassExam, ClassExamAdvice, ClassExamAttempt, ClassExamPaper, SchoolClass, User
from app.school import advice, curriculum, generation, jobs, paper, photo, stats
from app.school import blueprint as bp
from app.school.attempts import add_advice, record_attempt

router = APIRouter()

Subject = Literal["toan", "tieng_viet"]
Term = Literal["giua_hk1", "cuoi_hk1", "giua_hk2", "cuoi_hk2"]
EDITABLE_BLUEPRINT = ("draft", "blueprint_ready", "blueprint_approved", "paper_ready")
BUSY = ("blueprint_pending", "generating")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _loads(text: Optional[str], default):
    try:
        return json.loads(text) if text else default
    except ValueError:
        return default


# --- schemas ---------------------------------------------------------------------------------------------------------
class Mix(BaseModel):
    M1: int = Field(default=50, ge=0, le=100)
    M2: int = Field(default=30, ge=0, le=100)
    M3: int = Field(default=20, ge=0, le=100)


class ExamCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    subject: Subject
    term: Term
    mode: Literal["ai", "manual"] = "ai"
    n_questions: int = Field(default=10, ge=bp.MIN_QUESTIONS, le=bp.MAX_QUESTIONS)
    mix: Mix = Mix()
    duration_min: int = Field(default=35, ge=5, le=120)
    due_at: Optional[datetime] = None

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("title is required")
        return v

    @field_validator("mix")
    @classmethod
    def _mix(cls, v: Mix) -> Mix:
        if v.M1 + v.M2 + v.M3 != 100:
            raise ValueError("M1 + M2 + M3 must be 100")
        return v


class RejectRequest(BaseModel):
    note: str = Field(default="", max_length=generation.NOTE_LIMIT)


class BlueprintRowIn(BaseModel):
    outcome: str = Field(max_length=16)
    level: Literal["M1", "M2", "M3"]
    count: int = Field(ge=1, le=bp.MAX_QUESTIONS)
    item_points: Optional[List[float]] = None


class BlueprintIn(BaseModel):
    rows: List[BlueprintRowIn] = Field(min_length=1, max_length=40)


class ItemIn(BaseModel):
    no: int = Field(ge=1, le=bp.MAX_QUESTIONS)
    type: Literal["mcq", "dien_so", "dung_sai", "dien_nhieu"]
    question: str = Field(default="", max_length=paper.MAX_TEXT)
    options: Optional[List[str]] = Field(default=None, max_length=4)
    statements: Optional[List[str]] = Field(default=None, max_length=paper.MAX_BLANKS)
    answer: Any = None
    explanation: str = Field(default="", max_length=paper.MAX_TEXT)


_CONTENT = ("type", "question", "options", "statements", "answer")


class PaperIn(BaseModel):
    items: List[ItemIn] = Field(max_length=bp.MAX_QUESTIONS)


# --- helpers ---------------------------------------------------------------------------------------------------------
async def my_class(db: AsyncSession, teacher: User) -> SchoolClass:
    cls = (await db.execute(select(SchoolClass).where(SchoolClass.teacher_id == teacher.id))).scalar_one_or_none()
    if cls is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="Thầy/cô chưa được phân công lớp. Hãy liên hệ quản trị viên.")
    return cls


async def _exam(db: AsyncSession, cls: SchoolClass, exam_id: str) -> ClassExam:
    try:
        eid = uuid.UUID(exam_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy đề.") from exc
    exam = await db.get(ClassExam, eid)
    if exam is None or exam.class_id != cls.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy đề.")
    return exam


def _need(exam: ClassExam, *allowed: str, what: str) -> None:
    if exam.status not in allowed:
        if exam.status in BUSY:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="AI đang làm việc với đề này, đợi một chút.")
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Lúc này chưa thể {what}.")


def _scope(cls: SchoolClass, exam: ClassExam):
    return curriculum.scope(cls.grade, exam.subject, exam.term)


def _ai_left(exam: ClassExam) -> int:
    return max(0, settings.school_ai_blueprint_max_tries - (exam.blueprint_tries or 0))


def exam_summary(exam: ClassExam, cls: SchoolClass) -> Dict[str, Any]:
    opts = jobs.settings_of(exam)
    subj = curriculum.subject(cls.grade, exam.subject)
    return {
        "id": str(exam.id), "title": exam.title, "subject": exam.subject, "subject_title": subj.title if subj else "",
        "term": exam.term, "term_name": curriculum.TERM_NAMES.get(exam.term, exam.term), "origin": exam.origin,
        "status": exam.status, "duration_min": exam.duration_min,
        "due_at": exam.due_at.isoformat() if exam.due_at else None,
        "created_at": exam.created_at.isoformat() if exam.created_at else None,
        "published_at": exam.published_at.isoformat() if exam.published_at else None,
        "n_questions": opts.get("n"), "mix": opts.get("mix"),
        "ai_tries_used": exam.blueprint_tries or 0, "ai_tries_max": settings.school_ai_blueprint_max_tries,
        "ai_tries_left": _ai_left(exam), "blueprint_by": opts.get("blueprint_by"),
        "job_error": exam.job_error,
    }


def exam_detail(exam: ClassExam, cls: SchoolClass) -> Dict[str, Any]:
    out = exam_summary(exam, cls)
    opts = jobs.settings_of(exam)
    rows = _loads(exam.blueprint_json, None)
    scope = _scope(cls, exam)
    out["note"] = (curriculum.subject(cls.grade, exam.subject).note if curriculum.subject(cls.grade, exam.subject)
                   else "")
    out["blueprint"] = None
    if rows:
        out["blueprint"] = {"rows": rows, **bp.views(rows), "errors": bp.validate(rows, scope),
                            "notes": opts.get("blueprint_notes") or []}
    out["reject_notes"] = _loads(exam.reject_notes_json, [])
    out["can_reject"] = exam.status == "blueprint_ready" and opts.get("blueprint_by") == "ai"
    out["slots"] = generation.slots(rows) if rows and exam.status not in ("draft", "blueprint_pending",
                                                                          "blueprint_ready") else None
    doc = _loads(exam.paper_json, None)
    out["passage"] = (doc or {}).get("passage") or opts.get("passage")
    out["items"] = (doc or {}).get("items")
    out["check"] = _loads(exam.check_json, None)
    done = jobs.progress_of(exam.id) if exam.status == "generating" else None
    out["progress"] = {"done": done[0], "total": done[1]} if done else None
    return out


def _pick_passage(cls: SchoolClass, subject: str, term: str) -> Optional[Dict[str, str]]:
    if not any(o.passage for o in curriculum.scope(cls.grade, subject, term)):
        return None
    own = [p for p in reading.passages_for_grade(cls.grade) if p.grade == cls.grade] or \
        reading.passages_for_grade(cls.grade)
    if not own:
        return None
    p = secrets.choice(own)
    return {"id": p.id, "title": p.title, "text": p.text}


async def _roster(db: AsyncSession, cls: SchoolClass) -> List[Dict[str, Any]]:
    pupils = (await db.execute(select(User).where(User.school_class_id == cls.id)
                               .order_by(User.full_name))).scalars().all()
    return [{"id": str(u.id), "name": u.full_name or u.username, "avatar": u.avatar} for u in pupils]


def attempt_dict(a: ClassExamAttempt) -> Dict[str, Any]:
    return {"exam_id": str(a.exam_id), "student_id": str(a.student_id), "score": a.score,
            "per_item": _loads(a.per_item_json, []), "submitted_at": a.submitted_at}


# --- class and curriculum --------------------------------------------------------------------------------------------
@router.get("/class")
async def get_my_class(db: AsyncSession = Depends(get_db), teacher: User = Depends(require_teacher)):
    cls = await my_class(db, teacher)
    out = await class_out(db, cls, students=True)
    out["ai_subjects"] = [code for code in curriculum.SUBJECTS if curriculum.has_scope(cls.grade, code)]
    return out


@router.get("/curriculum")
async def get_curriculum(subject: Subject, term: Term, db: AsyncSession = Depends(get_db),
                         teacher: User = Depends(require_teacher)):
    cls = await my_class(db, teacher)
    if not curriculum.has_scope(cls.grade, subject):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail=f"Chưa có dữ liệu chương trình môn này cho lớp {cls.grade}.")
    return {**curriculum.scope_json(cls.grade, subject, term), "levels": curriculum.LEVEL_NAMES,
            "types": curriculum.QTYPE_NAMES, "default_mix": bp.DEFAULT_MIX}


# --- tests -----------------------------------------------------------------------------------------------------------
@router.get("/exams")
async def list_exams(db: AsyncSession = Depends(get_db), teacher: User = Depends(require_teacher)):
    cls = await my_class(db, teacher)
    exams = (await db.execute(select(ClassExam).where(ClassExam.class_id == cls.id)
                              .order_by(ClassExam.created_at.desc()))).scalars().all()
    attempts = (await db.execute(select(ClassExamAttempt.exam_id, ClassExamAttempt.student_id)
                                 .join(ClassExam, ClassExam.id == ClassExamAttempt.exam_id)
                                 .where(ClassExam.class_id == cls.id))).all()
    done: Dict[uuid.UUID, set] = {}
    for exam_id, student_id in attempts:
        done.setdefault(exam_id, set()).add(student_id)
    unseen = dict((await db.execute(
        select(ClassExamAdvice.exam_id, func.count()).join(ClassExam, ClassExam.id == ClassExamAdvice.exam_id)
        .where(ClassExam.class_id == cls.id, ClassExamAdvice.seen_at.is_(None))
        .group_by(ClassExamAdvice.exam_id))).all())
    return [{**exam_summary(e, cls), "done": len(done.get(e.id, ())), "advice_new": unseen.get(e.id, 0)}
            for e in exams]


@router.post("/exams", status_code=status.HTTP_201_CREATED)
async def create_exam(payload: ExamCreate, db: AsyncSession = Depends(get_db),
                      teacher: User = Depends(require_teacher)):
    cls = await my_class(db, teacher)
    if not curriculum.has_scope(cls.grade, payload.subject):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Chưa có dữ liệu chương trình môn này cho lớp {cls.grade}.")
    opts = {"n": payload.n_questions, "mix": payload.mix.model_dump(),
            "passage": _pick_passage(cls, payload.subject, payload.term)}
    exam = ClassExam(class_id=cls.id, teacher_id=teacher.id, title=payload.title, subject=payload.subject,
                     term=payload.term, origin=payload.mode,
                     status="blueprint_pending" if payload.mode == "ai" else "draft",
                     settings_json=json.dumps(opts, ensure_ascii=False), duration_min=payload.duration_min,
                     due_at=payload.due_at, reject_notes_json="[]", blueprint_tries=0)
    db.add(exam)
    await db.commit()
    if payload.mode == "ai":
        jobs.submit_blueprint(exam.id)
    return exam_detail(exam, cls)


@router.get("/exams/{exam_id}")
async def get_exam(exam_id: str, db: AsyncSession = Depends(get_db), teacher: User = Depends(require_teacher)):
    cls = await my_class(db, teacher)
    return exam_detail(await _exam(db, cls, exam_id), cls)


@router.delete("/exams/{exam_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_exam(exam_id: str, db: AsyncSession = Depends(get_db), teacher: User = Depends(require_teacher)):
    cls = await my_class(db, teacher)
    exam = await _exam(db, cls, exam_id)
    if exam.status in BUSY:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="AI đang làm việc với đề này, đợi một chút.")
    keys = await photo.delete_papers(db, exam_id=exam.id)
    for a in (await db.execute(select(ClassExamAttempt).where(ClassExamAttempt.exam_id == exam.id))).scalars():
        await db.delete(a)
    await db.delete(exam)
    await db.commit()
    await run_in_threadpool(photo.delete_photos, keys)


@router.post("/exams/{exam_id}/blueprint/generate")
async def generate_blueprint(exam_id: str, db: AsyncSession = Depends(get_db),
                             teacher: User = Depends(require_teacher)):
    """Start (or, after a failure, restart) the AI blueprint. A new proposal after one exists goes via reject."""
    cls = await my_class(db, teacher)
    exam = await _exam(db, cls, exam_id)
    _need(exam, "draft", what="nhờ AI lập ma trận")
    if _ai_left(exam) <= 0:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Đã dùng hết số lần AI lập ma trận cho đề này. Thầy/cô tự lập ma trận nhé.")
    exam.status = "blueprint_pending"
    exam.job_error = None
    await db.commit()
    jobs.submit_blueprint(exam.id)
    return exam_detail(exam, cls)


@router.post("/exams/{exam_id}/blueprint/reject")
async def reject_blueprint(exam_id: str, payload: RejectRequest, db: AsyncSession = Depends(get_db),
                           teacher: User = Depends(require_teacher)):
    cls = await my_class(db, teacher)
    exam = await _exam(db, cls, exam_id)
    _need(exam, "blueprint_ready", what="yêu cầu lập lại ma trận")
    if jobs.settings_of(exam).get("blueprint_by") == "teacher":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ma trận do thầy/cô lập: hãy sửa trực tiếp.")
    notes = _loads(exam.reject_notes_json, [])
    note = " ".join(payload.note.split())
    notes.append(note or "Giáo viên chưa đồng ý ma trận, hãy đề xuất phương án khác.")
    exam.reject_notes_json = json.dumps(notes, ensure_ascii=False)
    exam.job_error = None
    if _ai_left(exam) > 0:
        exam.status = "blueprint_pending"
        await db.commit()
        jobs.submit_blueprint(exam.id)
    else:
        exam.status = "draft"            # no AI tries left: the teacher writes it, starting from the last proposal
        exam.origin = "manual"
        await db.commit()
    return exam_detail(exam, cls)


@router.put("/exams/{exam_id}/blueprint")
async def save_blueprint(exam_id: str, payload: BlueprintIn, db: AsyncSession = Depends(get_db),
                         teacher: User = Depends(require_teacher)):
    """The teacher's own blueprint (or edits of the AI's). Saved even with problems; approving needs none."""
    cls = await my_class(db, teacher)
    exam = await _exam(db, cls, exam_id)
    _need(exam, *EDITABLE_BLUEPRINT, what="sửa ma trận")
    raw = [r.model_dump() for r in payload.rows]
    given = [r["item_points"] for r in raw]
    scope = _scope(cls, exam)
    if all(p is not None for p in given):
        rows = bp.finalize(raw, scope, item_points=given)
    else:
        rows = bp.finalize(raw, scope)
    exam.blueprint_json = json.dumps(rows, ensure_ascii=False)
    exam.paper_json = None
    exam.check_json = None
    exam.status = "blueprint_ready"
    exam.job_error = None
    opts = jobs.settings_of(exam)
    opts.update(blueprint_by="teacher", blueprint_notes=[], n=sum(r["count"] for r in rows))
    exam.settings_json = json.dumps(opts, ensure_ascii=False)
    await db.commit()
    return exam_detail(exam, cls)


@router.post("/exams/{exam_id}/blueprint/approve")
async def approve_blueprint(exam_id: str, db: AsyncSession = Depends(get_db),
                            teacher: User = Depends(require_teacher)):
    cls = await my_class(db, teacher)
    exam = await _exam(db, cls, exam_id)
    _need(exam, "blueprint_ready", what="duyệt ma trận")
    errors = bp.validate(_loads(exam.blueprint_json, []), _scope(cls, exam))
    if errors:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=errors[0])
    exam.status = "blueprint_approved"
    await db.commit()
    return exam_detail(exam, cls)


@router.post("/exams/{exam_id}/paper/generate")
async def generate_paper(exam_id: str, db: AsyncSession = Depends(get_db), teacher: User = Depends(require_teacher)):
    cls = await my_class(db, teacher)
    exam = await _exam(db, cls, exam_id)
    _need(exam, "blueprint_approved", "paper_ready", what="sinh đề")
    exam.status = "generating"
    exam.job_error = None
    await db.commit()
    jobs.submit_paper(exam.id)
    return exam_detail(exam, cls)


@router.put("/exams/{exam_id}/paper")
async def save_paper(exam_id: str, payload: PaperIn, db: AsyncSession = Depends(get_db),
                     teacher: User = Depends(require_teacher)):
    """The teacher writes or edits the questions; each goes back through the same checks as the AI's."""
    cls = await my_class(db, teacher)
    exam = await _exam(db, cls, exam_id)
    _need(exam, "blueprint_approved", "paper_ready", what="sửa đề")
    rows = _loads(exam.blueprint_json, [])
    given = {i.no: i.model_dump() for i in payload.items}
    doc = _loads(exam.paper_json, {}) or {}
    before = {it.get("no"): it for it in doc.get("items") or []}
    items = []
    for slot in generation.slots(rows):
        raw = given.get(slot["no"]) or {"type": slot["type"], "question": ""}
        item, _ = paper.finish_item(raw, no=slot["no"], row={"id": slot["row"], "outcome": slot["outcome"],
                                                             "level": slot["level"]},
                                    points=slot["points"], qtype=raw.get("type") or slot["type"])
        old = before.get(slot["no"]) or {}
        if all(old.get(k) == item.get(k) for k in _CONTENT):
            for k in ("key", "source", "warnings"):     # unchanged: still the code's / the AI's question
                if old.get(k):
                    item[k] = old[k]
        else:
            item["source"] = "teacher"
        items.append(item)
    passage = doc.get("passage") or jobs.settings_of(exam).get("passage")
    exam.paper_json = json.dumps({"passage": passage, "items": items}, ensure_ascii=False)
    exam.check_json = json.dumps(paper.check(items, rows), ensure_ascii=False)
    exam.status = "paper_ready"
    await db.commit()
    return exam_detail(exam, cls)


@router.post("/exams/{exam_id}/publish")
async def publish_exam(exam_id: str, db: AsyncSession = Depends(get_db), teacher: User = Depends(require_teacher)):
    cls = await my_class(db, teacher)
    exam = await _exam(db, cls, exam_id)
    _need(exam, "paper_ready", what="giao đề")
    items = (_loads(exam.paper_json, {}) or {}).get("items") or []
    report = paper.check(items, _loads(exam.blueprint_json, []))
    exam.check_json = json.dumps(report, ensure_ascii=False)
    if not report["ok"]:
        await db.commit()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="Đề còn câu chưa đạt khi đối chiếu với ma trận. Hãy sửa các câu có dấu ⚠ trước.")
    exam.status = "published"
    exam.published_at = _now()
    await db.commit()
    return exam_detail(exam, cls)


@router.post("/exams/{exam_id}/close")
async def close_exam(exam_id: str, db: AsyncSession = Depends(get_db), teacher: User = Depends(require_teacher)):
    cls = await my_class(db, teacher)
    exam = await _exam(db, cls, exam_id)
    _need(exam, "published", what="đóng đề")
    exam.status = "closed"
    await db.commit()
    return exam_detail(exam, cls)


@router.post("/exams/{exam_id}/reopen")
async def reopen_exam(exam_id: str, db: AsyncSession = Depends(get_db), teacher: User = Depends(require_teacher)):
    cls = await my_class(db, teacher)
    exam = await _exam(db, cls, exam_id)
    _need(exam, "closed", what="mở lại đề")
    exam.status = "published"
    await db.commit()
    return exam_detail(exam, cls)


@router.get("/exams/{exam_id}/export")
async def export_exam(exam_id: str, answers: bool = Query(default=True), db: AsyncSession = Depends(get_db),
                      teacher: User = Depends(require_teacher)):
    cls = await my_class(db, teacher)
    exam = await _exam(db, cls, exam_id)
    rows = _loads(exam.blueprint_json, None)
    doc = _loads(exam.paper_json, None)
    if not rows or not doc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Đề chưa có câu hỏi để xuất.")
    subj = curriculum.subject(cls.grade, exam.subject)
    data = paper.to_docx(title=exam.title, class_name=cls.name, subject=subj.title if subj else exam.subject,
                         term=curriculum.TERM_NAMES.get(exam.term, exam.term), duration_min=exam.duration_min,
                         views=bp.views(rows), items=doc.get("items") or [], passage=doc.get("passage"),
                         include_answers=answers)
    return Response(content=data,
                    media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="de-{exam.id.hex[:8]}.docx"'})


# --- tests done on paper ---------------------------------------------------------------------------------------------
class ConfirmPaper(BaseModel):
    # {"<no>": option index | number | [true/false, …] | [number | null, …] | null}; null = the pupil left it blank. Every question is needed.
    answers: Dict[str, Any]


async def _paper(db: AsyncSession, exam: ClassExam, paper_id: str, *, lock: bool = False) -> ClassExamPaper:
    missing = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy bài làm.")
    try:
        pid = uuid.UUID(paper_id)
    except ValueError as exc:
        raise missing from exc
    query = select(ClassExamPaper).where(ClassExamPaper.id == pid, ClassExamPaper.exam_id == exam.id)
    row = (await db.execute(query.with_for_update() if lock else query)).scalar_one_or_none()
    if row is None:
        raise missing
    return row


def _need_waiting(row: ClassExamPaper) -> None:
    if row.status not in photo.WAITING:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Bài này đã được xử lý rồi.")


def paper_out(row: ClassExamPaper, pupil: Optional[User], score: Optional[float] = None) -> Dict[str, Any]:
    read = _loads(row.read_json, {})
    return {"id": str(row.id), "student_id": str(row.student_id),
            "name": (pupil.full_name or pupil.username) if pupil else "", "avatar": pupil.avatar if pupil else None,
            "status": row.status, "photos": len(photo.keys_of(row)), "job_error": row.job_error, "score": score,
            "unclear": sum(1 for a in read.values() if a.get("unclear")),
            "created_at": row.created_at.isoformat() if row.created_at else None}


@router.get("/exams/{exam_id}/papers")
async def list_papers(exam_id: str, db: AsyncSession = Depends(get_db), teacher: User = Depends(require_teacher)):
    cls = await my_class(db, teacher)
    exam = await _exam(db, cls, exam_id)
    rows = (await db.execute(select(ClassExamPaper, User, ClassExamAttempt.score)
                             .join(User, User.id == ClassExamPaper.student_id)
                             .outerjoin(ClassExamAttempt, ClassExamAttempt.id == ClassExamPaper.attempt_id)
                             .where(ClassExamPaper.exam_id == exam.id).order_by(ClassExamPaper.created_at))).all()
    return [paper_out(row, pupil, score) for row, pupil, score in rows]


@router.post("/exams/{exam_id}/papers", status_code=status.HTTP_202_ACCEPTED)
@limiter.limit("200/hour")
async def upload_paper(request: Request, exam_id: str, student_id: str = Form(...),
                       files: List[UploadFile] = File(...), db: AsyncSession = Depends(get_db),
                       teacher: User = Depends(require_teacher)):
    """Hand in a pupil's paper for them, also after the test has closed (sheets collected in class)."""
    cls = await my_class(db, teacher)
    exam = await _exam(db, cls, exam_id)
    _need(exam, "published", "closed", what="nộp bài làm trên giấy")
    try:
        pupil = await db.get(User, uuid.UUID(student_id))
    except ValueError:
        pupil = None
    if pupil is None or pupil.school_class_id != cls.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy học sinh trong lớp.")
    return paper_out(await receive(db, exam, pupil, files), pupil)


@router.get("/exams/{exam_id}/papers/{paper_id}")
async def get_paper(exam_id: str, paper_id: str, db: AsyncSession = Depends(get_db),
                    teacher: User = Depends(require_teacher)):
    """The answers as read. The key is left out so that it does not steer what the teacher sees in the photo."""
    cls = await my_class(db, teacher)
    exam = await _exam(db, cls, exam_id)
    row = await _paper(db, exam, paper_id)
    return {**paper_out(row, await db.get(User, row.student_id)), "read": _loads(row.read_json, {}),
            "items": paper.public_items(photo.items_of(exam))}


@router.get("/exams/{exam_id}/papers/{paper_id}/photos/{number}")
async def get_paper_photo(exam_id: str, paper_id: str, number: int, db: AsyncSession = Depends(get_db),
                          teacher: User = Depends(require_teacher)):
    cls = await my_class(db, teacher)
    row = await _paper(db, await _exam(db, cls, exam_id), paper_id)
    keys = photo.keys_of(row)
    if not 1 <= number <= len(keys):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy ảnh.")
    try:
        data = await run_in_threadpool(photo.load_photo, keys[number - 1])
    except Exception as exc:  # noqa: BLE001 - storage down or photo gone
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Chưa tải được ảnh.") from exc
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


@router.post("/exams/{exam_id}/papers/{paper_id}/confirm")
async def confirm_paper(exam_id: str, paper_id: str, payload: ConfirmPaper, db: AsyncSession = Depends(get_db),
                        teacher: User = Depends(require_teacher)):
    """Grade the answers the teacher checked. The attempt counts from when the photos were handed in."""
    cls = await my_class(db, teacher)
    exam = await _exam(db, cls, exam_id)
    items = photo.items_of(exam)
    answers: Dict[str, Any] = {}
    for item in items:
        no = str(item["no"])
        value = payload.answers.get(no)
        clean = None if value is None else photo.clean_answer(item, value)
        if no not in payload.answers or (value is not None and clean is None):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"Câu {no} chưa có câu trả lời hợp lệ. Hãy nhập hoặc đánh dấu bỏ trống.")
        answers[no] = clean
    row = await _paper(db, exam, paper_id, lock=True)      # a second click waits here, then finds it graded
    _need_waiting(row)
    pupil = (await db.execute(select(User).where(User.id == row.student_id).with_for_update())).scalar_one()
    attempt, graded, first = await record_attempt(db, exam, pupil, items, answers, started_at=None,
                                              submitted_at=row.created_at)
    await db.flush()
    row.attempt_id, row.status, row.reviewed_at, row.job_error = attempt.id, "graded", _now(), None
    await db.commit()
    if first:
        jobs.submit_advice()
    return paper_out(row, pupil, graded["score"])


@router.post("/exams/{exam_id}/papers/{paper_id}/return")
async def return_paper(exam_id: str, paper_id: str, db: AsyncSession = Depends(get_db),
                       teacher: User = Depends(require_teacher)):
    """Ask for new photos (blurred, cut off, wrong sheet)."""
    cls = await my_class(db, teacher)
    row = await _paper(db, await _exam(db, cls, exam_id), paper_id, lock=True)
    _need_waiting(row)
    row.status, row.reviewed_at = "returned", _now()
    await db.commit()
    return paper_out(row, await db.get(User, row.student_id))


# --- statistics ------------------------------------------------------------------------------------------------------
@router.get("/exams/{exam_id}/stats")
async def exam_statistics(exam_id: str, db: AsyncSession = Depends(get_db), teacher: User = Depends(require_teacher)):
    cls = await my_class(db, teacher)
    exam = await _exam(db, cls, exam_id)
    items = (_loads(exam.paper_json, {}) or {}).get("items") or []
    attempts = (await db.execute(select(ClassExamAttempt).where(ClassExamAttempt.exam_id == exam.id))).scalars().all()
    roster = await _roster(db, cls)
    ids = {r["id"] for r in roster}
    data = [attempt_dict(a) for a in attempts if str(a.student_id) in ids]
    return {"exam": exam_summary(exam, cls), **stats.exam_stats(items, roster, data)}


# --- advice per pupil (app/school/advice.py) -------------------------------------------------------------------------
async def _without_advice(db: AsyncSession, exam: ClassExam, pupils: set) -> List[ClassExamAttempt]:
    """First attempts that have no advice yet (graded before the feature, or it failed)."""
    have = set((await db.execute(select(ClassExamAdvice.student_id)
                                 .where(ClassExamAdvice.exam_id == exam.id))).scalars())
    firsts: Dict[uuid.UUID, ClassExamAttempt] = {}
    for a in (await db.execute(select(ClassExamAttempt).where(ClassExamAttempt.exam_id == exam.id)
                               .order_by(ClassExamAttempt.submitted_at))).scalars():
        if a.student_id not in have and str(a.student_id) in pupils:
            firsts.setdefault(a.student_id, a)
    return list(firsts.values())


@router.get("/exams/{exam_id}/advice")
async def exam_advice(exam_id: str, db: AsyncSession = Depends(get_db), teacher: User = Depends(require_teacher)):
    """One advice per pupil who took the test, those who need the most help first."""
    cls = await my_class(db, teacher)
    exam = await _exam(db, cls, exam_id)
    roster = {r["id"]: r for r in await _roster(db, cls)}
    rows = (await db.execute(select(ClassExamAdvice, ClassExamAttempt.score)
                             .join(ClassExamAttempt, ClassExamAttempt.id == ClassExamAdvice.attempt_id)
                             .where(ClassExamAdvice.exam_id == exam.id))).all()
    out = []
    for row, score in rows:
        pupil = roster.get(str(row.student_id))
        if pupil is None:
            continue
        facts = _loads(row.facts_json, {})
        out.append({"student_id": pupil["id"], "name": pupil["name"], "avatar": pupil["avatar"], "score": score,
                    "need": advice.need(facts), "text": row.wording, "source": row.source, "status": row.status,
                    "new": row.seen_at is None, **facts})
    out.sort(key=lambda a: (-a["need"], a["score"], a["name"]))
    return {"pupils": out, "missing": len(await _without_advice(db, exam, set(roster)))}


@router.post("/exams/{exam_id}/advice/seen", status_code=status.HTTP_204_NO_CONTENT)
async def advice_seen(exam_id: str, db: AsyncSession = Depends(get_db), teacher: User = Depends(require_teacher)):
    exam = await _exam(db, await my_class(db, teacher), exam_id)
    await db.execute(update(ClassExamAdvice).where(ClassExamAdvice.exam_id == exam.id,
                                                   ClassExamAdvice.seen_at.is_(None)).values(seen_at=_now()))
    await db.commit()


@router.post("/exams/{exam_id}/advice/generate")
@limiter.limit("20/minute")
async def generate_advice(request: Request, exam_id: str, db: AsyncSession = Depends(get_db),
                          teacher: User = Depends(require_teacher)):
    """Write the advice missing for attempts already graded."""
    cls = await my_class(db, teacher)
    exam = await _exam(db, cls, exam_id)
    missing = await _without_advice(db, exam, {r["id"] for r in await _roster(db, cls)})
    added = 0
    for attempt in missing:
        added += await add_advice(db, attempt)
    await db.commit()
    if added:
        jobs.submit_advice()
    return {"added": added}


@router.get("/stats/mastery")
async def class_mastery(db: AsyncSession = Depends(get_db), teacher: User = Depends(require_teacher)):
    """Each pupil's Elo mastery per practice topic (app/kids/elo.py); only topics where some pupil has enough answers."""
    cls = await my_class(db, teacher)
    roster = await _roster(db, cls)
    codes = [code for _, code in elo.grade_topics(cls.grade)]
    by_pupil = await elo.mastery_many(db, [uuid.UUID(r["id"]) for r in roster], codes)
    return stats.mastery_table(roster, [(c, skill_report.skill_label(c)) for c in codes], by_pupil)


@router.get("/stats/students")
async def class_statistics(semester: Optional[int] = Query(None, ge=1, le=2), db: AsyncSession = Depends(get_db),
                           teacher: User = Depends(require_teacher)):
    """Scores of every pupil on every published test; ``semester`` 1/2 keeps that semester's tests only (the same
    tests the admin's ranking counts)."""
    cls = await my_class(db, teacher)
    query = select(ClassExam).where(ClassExam.class_id == cls.id, ClassExam.status.in_(("published", "closed")))
    if semester is not None:
        query = query.where(ClassExam.term.in_(stats.SEMESTER_TERMS[semester]))
    exams = (await db.execute(query.order_by(ClassExam.published_at))).scalars().all()
    attempts = (await db.execute(select(ClassExamAttempt).where(
        ClassExamAttempt.exam_id.in_([e.id for e in exams] or [uuid.uuid4()])))).scalars().all()
    roster = await _roster(db, cls)
    return stats.class_table([{"id": str(e.id), "title": e.title} for e in exams], roster,
                             [attempt_dict(a) for a in attempts])
