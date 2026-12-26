"""Receiving the photos of a paper, shared by the pupil's and the teacher's routes."""
import json
import logging
import uuid
from typing import List

from asa_common.principal import Principal
from fastapi import HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ClassExam, ClassExamPaper
from app.school import photo

logger = logging.getLogger(__name__)
ALREADY_WAITING = "Bài này đã nộp ảnh rồi và đang chờ thầy cô xem."


async def receive(db: AsyncSession, exam: ClassExam, pupil: Principal, files: List[UploadFile]) -> ClassExamPaper:
    """Check and store the photos, then start reading them. A returned paper is replaced by the new one."""
    if not 1 <= len(files) <= photo.MAX_PHOTOS:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"Mỗi bài nộp từ 1 đến {photo.MAX_PHOTOS} ảnh.")
    before = (await db.execute(select(ClassExamPaper).where(
        ClassExamPaper.exam_id == exam.id, ClassExamPaper.student_id == pupil.id))).scalars().all()
    if any(p.status in photo.WAITING for p in before):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=ALREADY_WAITING)
    try:
        photos = [await run_in_threadpool(photo.clean_photo, f.file) for f in files]
    except photo.PhotoError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    paper_id, exam_id = uuid.uuid4(), exam.id
    try:
        keys = await run_in_threadpool(photo.store_photos, paper_id, exam_id, photos)
    except Exception as exc:  # noqa: BLE001 - storage down
        logger.warning("Could not store exam photos", exc_info=True)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY,
                            detail="Chưa lưu được ảnh. Em thử lại sau nhé!") from exc
    replaced: List[str] = []
    for old in before:
        if old.status == "returned":
            replaced += photo.keys_of(old)
            await db.delete(old)
    row = ClassExamPaper(id=paper_id, exam_id=exam_id, student_id=pupil.id, status="reading",
                         object_keys_json=json.dumps(keys), read_json="{}")
    db.add(row)
    try:
        await db.commit()
    except IntegrityError as exc:            # two uploads at once: the unique index lets one through
        await db.rollback()
        await run_in_threadpool(photo.delete_photos, keys)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=ALREADY_WAITING) from exc
    await run_in_threadpool(photo.delete_photos, replaced)
    photo.submit(paper_id)
    return row
