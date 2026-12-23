"""Practice tests done on paper: photos of the sheet → answers read by a vision model → checked by the teacher.

The model only READS. It gets the question numbers, types and option letters, never the key, and it never grades:
``app.school.paper.grade`` does, after the teacher has compared the answers with the photo. Whatever is missing, of
the wrong form or different between two photos becomes ``unclear`` with no value: a wrong guess that looks certain is
worse for a pupil than a question the teacher has to type.

Photos are re-encoded as JPEG before they are stored (no metadata, so no GPS position), live in the private MinIO
bucket under ``exam-papers/`` and are deleted ``SCHOOL_PHOTO_RETENTION_DAYS`` after the teacher's decision.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, BinaryIO, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from fastapi.concurrency import run_in_threadpool
from PIL import Image, ImageOps
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import app.core.database as coredb
from app.config import settings
from app.models.models import ClassExam, ClassExamPaper
from app.school.paper import LETTERS, _whole, blanks

logger = logging.getLogger(__name__)

MAX_PHOTOS = 4
MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_BODY_BYTES = MAX_PHOTOS * MAX_PHOTO_BYTES + 1024 * 1024
MAX_PIXELS = 64_000_000
MAX_SIDE = 1600                      # about 140 dpi for an A4 sheet: enough for handwriting, affordable for the model
FORMATS = ("JPEG", "PNG", "WEBP")
PREFIX = "exam-papers/"
WAITING = ("reading", "review")
PURGE_EVERY_S = 24 * 3600
ORPHAN_AGE = timedelta(hours=1)      # younger objects may belong to an upload whose row is not committed yet

Reader = Callable[[bytes, str, Dict[str, Any]], str]   # (jpeg, prompt, json schema) → the model's reply


class PhotoError(ValueError):
    """A photo that cannot be used; the message is shown to the pupil."""


# --- photos ----------------------------------------------------------------------------------------------------------
def clean_photo(fileobj: BinaryIO) -> bytes:
    """Check one uploaded file and return it upright, reduced and without metadata, as JPEG."""
    fileobj.seek(0, 2)
    if fileobj.tell() > MAX_PHOTO_BYTES:
        raise PhotoError("Ảnh nặng quá 10 MB. Em chụp lại nhé!")
    fileobj.seek(0)
    try:
        with Image.open(fileobj, formats=FORMATS) as img:
            if img.width * img.height > MAX_PIXELS:
                raise PhotoError("Ảnh lớn quá. Em chụp lại nhé!")
            img.draft("RGB", (MAX_SIDE, MAX_SIDE))      # JPEG only: decode at a reduced size
            upright = ImageOps.exif_transpose(img)
            if upright.mode in ("RGBA", "LA", "P"):
                upright = upright.convert("RGBA")
                page = Image.new("RGB", upright.size, "white")
                page.paste(upright, mask=upright.getchannel("A"))
            else:
                page = upright.convert("RGB")
            page.thumbnail((MAX_SIDE, MAX_SIDE))
            page.info.clear()
            out = io.BytesIO()
            page.save(out, "JPEG", quality=88)
            return out.getvalue()
    except PhotoError:
        raise
    except Exception as exc:  # noqa: BLE001 - Pillow raises many types on a damaged or disguised file
        raise PhotoError("Tệp này không phải ảnh đọc được. Em chụp lại bằng ảnh JPG hoặc PNG nhé!") from exc


def store_photos(paper_id: uuid.UUID, exam_id: uuid.UUID, photos: Sequence[bytes]) -> List[str]:
    """Write the photos to MinIO (blocking) and return their keys; nothing is left behind on failure."""
    client, bucket = coredb.minio_client, settings.minio_bucket
    keys: List[str] = []
    try:
        if not client.bucket_exists(bucket):
            client.make_bucket(bucket)
        for n, data in enumerate(photos, 1):
            key = f"{PREFIX}{exam_id}/{paper_id}/{n}.jpg"
            client.put_object(bucket, key, io.BytesIO(data), length=len(data), content_type="image/jpeg")
            keys.append(key)
    except Exception:
        delete_photos(keys)
        raise
    return keys


def load_photo(key: str) -> bytes:
    response = coredb.minio_client.get_object(settings.minio_bucket, key)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()


def delete_photos(keys: Iterable[str]) -> None:
    """Best effort: what fails here is found again by ``purge``."""
    for key in keys:
        try:
            coredb.minio_client.remove_object(settings.minio_bucket, key)
        except Exception:  # noqa: BLE001
            logger.warning("Could not delete exam photo %s; the daily clean-up will retry", key, exc_info=True)


def keys_of(row: ClassExamPaper) -> List[str]:
    try:
        return list(json.loads(row.object_keys_json or "[]"))
    except ValueError:
        return []


async def delete_papers(db: AsyncSession, *, exam_id: Optional[uuid.UUID] = None,
                        student_id: Optional[uuid.UUID] = None) -> List[str]:
    """Delete the papers of a test or a pupil (the caller commits, then passes the keys to ``delete_photos``)."""
    if (exam_id is None) == (student_id is None):
        raise ValueError("Give exactly one of exam_id and student_id")
    where = ClassExamPaper.exam_id == exam_id if exam_id else ClassExamPaper.student_id == student_id
    keys: List[str] = []
    for row in (await db.execute(select(ClassExamPaper).where(where))).scalars().all():
        keys += keys_of(row)
        await db.delete(row)
    await db.flush()
    return keys


# --- answers ---------------------------------------------------------------------------------------------------------
def clean_answer(item: Mapping[str, Any], value: Any) -> Any:
    """An answer in the form ``paper.grade`` takes, or None when it is not a complete valid one.

    Several blanks: the model's text needs every number, the teacher's list may have None where the pupil left a blank.
    """
    t = item["type"]
    if t == "mcq":
        if isinstance(value, str):
            letter = value.strip().rstrip(".)").upper()
            value = LETTERS.find(letter) if len(letter) == 1 else -1
        ok = isinstance(value, int) and not isinstance(value, bool) and 0 <= value < len(item["options"])
        return value if ok else None
    if t == "dien_so":
        text = str(value).strip() if isinstance(value, (int, str)) and not isinstance(value, bool) else ""
        return int(text) if text.isascii() and text.isdigit() and len(text) <= 6 else None
    if t == "dien_nhieu":
        typed = isinstance(value, list)
        values = value if typed else str(value or "").split(",")
        numbers = [_whole(v) for v in values]
        empty = [typed and v is None for v in values]
        ok = len(numbers) == blanks(item["statements"]) and all(n is not None or e for n, e in zip(numbers, empty))
        return numbers if ok else None
    if isinstance(value, str):
        value = value.replace(",", " ").split()
    if not isinstance(value, list) or len(value) != len(item["statements"]):
        return None
    words = {"Đ": True, "ĐÚNG": True, "S": False, "SAI": False}
    marks = [v if isinstance(v, bool) else words.get(str(v).strip().upper()) for v in value]
    return None if None in marks else marks


def build_prompt(items: Sequence[Mapping[str, Any]]) -> str:
    """What to look for. Built from numbers and types only: the key must never reach the model."""
    lines = []
    for it in items:
        if it["type"] == "mcq":
            lines.append(f"- Câu {it['no']}: khoanh một chữ trong {', '.join(LETTERS[:len(it['options'])])}. "
                         "value = chữ được khoanh.")
        elif it["type"] == "dien_so":
            lines.append(f"- Câu {it['no']}: viết một số vào ô trả lời. value = số đó, chép đúng từng chữ số.")
        elif it["type"] == "dien_nhieu":
            lines.append(f"- Câu {it['no']}: {blanks(it['statements'])} ô trống, mỗi ô một số. value = các số theo "
                         "thứ tự từ trái sang phải, từ trên xuống dưới, cách nhau bằng dấu phẩy; có ô trống hoặc "
                         "không đọc được thì unclear là true.")
        else:
            lines.append(f"- Câu {it['no']}: {len(it['statements'])} ý, mỗi ý khoanh Đ hoặc S. "
                         "value = các chữ theo thứ tự, cách nhau bằng dấu phẩy, ví dụ “Đ,S”.")
    return ("Đây là ảnh chụp bài làm trên giấy của một học sinh tiểu học. Hãy CHÉP LẠI câu trả lời em đã viết hoặc "
            "khoanh. Không giải bài, không sửa lỗi của em, không đoán: em làm sai thì vẫn chép đúng như trên giấy.\n"
            "Các câu trong đề:\n" + "\n".join(lines) + "\n"
            "Chỉ trả về những câu nhìn thấy trong ảnh này. Nếu câu bị bỏ trống, bị mờ, bị che, tẩy xóa hoặc không chắc "
            "chắn thì để value là chuỗi rỗng và unclear là true.\n"
            'Trả về JSON: {"answers": [{"no": số câu, "value": "...", "unclear": true hoặc false}]}')


ANSWER_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {"answers": {"type": "array", "items": {
        "type": "object",
        "properties": {"no": {"type": "integer"}, "value": {"type": "string"}, "unclear": {"type": "boolean"}},
        "required": ["no", "value", "unclear"]}}},
    "required": ["answers"],
}


def parse_reply(items: Sequence[Mapping[str, Any]], reply: str) -> Dict[int, List[Any]]:
    """{question number: valid values the model gave for it} from one photo. Raises ValueError if not JSON."""
    data = json.loads(reply)
    answers = data.get("answers") if isinstance(data, dict) else None
    if not isinstance(answers, list):
        raise ValueError("no answers in the model's reply")
    by_no = {it["no"]: it for it in items}
    out: Dict[int, List[Any]] = {}
    for a in answers:
        no = a.get("no") if isinstance(a, dict) else None
        if not isinstance(no, int) or no not in by_no or a.get("unclear") is not False:
            continue
        value = clean_answer(by_no[no], a.get("value"))
        if value is not None:
            out.setdefault(no, []).append(value)
    return out


def merge(items: Sequence[Mapping[str, Any]], pages: Sequence[Mapping[int, List[Any]]]) -> Dict[str, Dict[str, Any]]:
    """{"<no>": {"value", "unclear"}} for every question; different readings of one question make it unclear."""
    out: Dict[str, Dict[str, Any]] = {}
    for it in items:
        seen = [v for page in pages for v in page.get(it["no"], [])]
        agreed = bool(seen) and all(v == seen[0] for v in seen)
        out[str(it["no"])] = {"value": seen[0] if agreed else None, "unclear": not agreed}
    return out


# --- background reading ----------------------------------------------------------------------------------------------
_tasks: Set[asyncio.Task] = set()
_reader: Optional[Reader] = None
_one_at_a_time = asyncio.Semaphore(1)       # a whole class uploads at once; the vision model takes one photo at a time


def _vlm_reader(jpeg: bytes, prompt: str, schema: Dict[str, Any]) -> str:
    from app.rag.formula_extraction import VLMExtractor

    return VLMExtractor(timeout_s=settings.school_photo_timeout_s).ask(jpeg, prompt, mime="image/jpeg", schema=schema)


def set_reader(reader: Optional[Reader]) -> None:
    """Tests swap in a fake model."""
    global _reader, _one_at_a_time
    _reader = reader
    _one_at_a_time = asyncio.Semaphore(1)


def submit(paper_id: uuid.UUID) -> None:
    task = asyncio.get_running_loop().create_task(_run(paper_id))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def drain() -> None:
    """Wait for every running job (tests)."""
    while _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)


def _read_one(key: str, items: Sequence[Mapping[str, Any]]) -> Dict[int, List[Any]]:
    return parse_reply(items, (_reader or _vlm_reader)(load_photo(key), build_prompt(items), ANSWER_SCHEMA))


def items_of(exam: ClassExam) -> List[Dict[str, Any]]:
    try:
        return (json.loads(exam.paper_json or "{}") or {}).get("items") or []
    except ValueError:
        return []


async def _waiting(paper_id: uuid.UUID) -> Optional[Tuple[List[str], List[Dict[str, Any]]]]:
    async with coredb.async_session() as session:
        row = await session.get(ClassExamPaper, paper_id)
        if row is None or row.status != "reading":
            return None
        return keys_of(row), items_of(await session.get(ClassExam, row.exam_id))


async def _run(paper_id: uuid.UUID) -> None:
    """Read every photo, then hand the paper to the teacher, also when the model failed (they type the answers)."""
    async with _one_at_a_time:
        pages: List[Dict[int, List[Any]]] = []
        failed = 0
        index = 0
        while True:
            # Looked up again before each photo: the teacher may have finished or deleted the paper by hand.
            work = await _waiting(paper_id)
            if work is None:
                return
            keys, items = work
            if index >= len(keys):
                break
            try:
                pages.append(await run_in_threadpool(_read_one, keys[index], items))
            except Exception as exc:  # noqa: BLE001 - recorded for the teacher
                failed += 1
                logger.warning("Reading photo %d of exam paper %s failed: %s", index + 1, paper_id, type(exc).__name__,
                               exc_info=True)
            index += 1
        async with coredb.async_session() as session:
            row = (await session.execute(select(ClassExamPaper).where(ClassExamPaper.id == paper_id)
                                         .with_for_update())).scalar_one_or_none()
            if row is None or row.status != "reading":
                return
            row.read_json = json.dumps(merge(items, pages), ensure_ascii=False)
            row.status = "review"
            row.job_error = (f"AI không đọc được {failed}/{len(keys)} ảnh. Thầy/cô xem ảnh và nhập các câu còn thiếu."
                             if failed else None)
            await session.commit()


async def recover_interrupted(db: AsyncSession) -> int:
    """After a restart: read again the papers that were being read (their photos are stored)."""
    ids = (await db.execute(select(ClassExamPaper.id).where(ClassExamPaper.status == "reading")
                            .order_by(ClassExamPaper.created_at))).scalars().all()
    for paper_id in ids:
        submit(paper_id)
    return len(ids)


# --- clean-up --------------------------------------------------------------------------------------------------------
def _stored() -> List[Tuple[str, Optional[datetime]]]:
    client, bucket = coredb.minio_client, settings.minio_bucket
    if not client.bucket_exists(bucket):
        return []
    return [(o.object_name, o.last_modified) for o in client.list_objects(bucket, prefix=PREFIX, recursive=True)]


async def purge(now: Optional[datetime] = None) -> int:
    """Delete photos past their retention, and stored photos no paper refers to any more."""
    now = now or datetime.now(timezone.utc)
    listed = await run_in_threadpool(_stored)
    async with coredb.async_session() as session:
        old = (await session.execute(select(ClassExamPaper).where(
            ClassExamPaper.reviewed_at < now - timedelta(days=settings.school_photo_retention_days),
            ClassExamPaper.object_keys_json != "[]"))).scalars().all()
        for row in old:
            row.object_keys_json = "[]"
        await session.commit()
        kept = {key for text in (await session.execute(select(ClassExamPaper.object_keys_json))).scalars()
                for key in json.loads(text or "[]")}
    gone = [key for key, modified in listed
            if key not in kept and (modified is None or modified < now - ORPHAN_AGE)]
    await run_in_threadpool(delete_photos, gone)
    return len(gone)


async def purge_forever() -> None:
    while True:
        try:
            removed = await purge()
            if removed:
                logger.info("Deleted %d exam photo(s) no longer needed.", removed)
        except Exception:  # noqa: BLE001 - try again next time
            logger.warning("Exam photo clean-up failed", exc_info=True)
        await asyncio.sleep(PURGE_EVERY_S)
