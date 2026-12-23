"""Practice tests done on paper: photo clean-up, reading by a (fake) vision model, teacher confirmation, privacy."""
import io
import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image
from sqlalchemy import select

import app.core.database as coredb
from app.config import settings
from app.models.models import ClassExam, ClassExamAttempt, ClassExamPaper, User
from app.rag.formula_extraction import VLM_PROMPT, VLMExtractor
from app.school import photo
from tests.test_school_api import _pupil, _register, _school

ITEMS = [
    {"no": 1, "type": "mcq", "question": "3 + 4 = ?", "options": ["5", "7", "9"], "answer": 1, "points": 4.0,
     "level": "M1", "outcome": "T1.SO.09", "explanation": "BI-MAT"},
    {"no": 2, "type": "dien_so", "question": "10 + 7 = ?", "answer": 17, "points": 3.0, "level": "M1",
     "outcome": "T1.SO.09"},
    {"no": 3, "type": "dung_sai", "question": "Đúng hay sai?", "statements": ["2 < 3", "5 = 6"],
     "answer": [True, False], "points": 3.0, "level": "M2", "outcome": "T1.SO.08"},
]
RIGHT = {"1": 1, "2": 17, "3": [True, False]}


def reply(*answers):
    return json.dumps({"answers": [{"no": n, "value": v, "unclear": u} for n, v, u in answers]})


ALL_READ = reply((1, "B", False), (2, "17", False), (3, "Đ,S", False))


class FakeMinio:
    def __init__(self):
        self.objects, self.broken = {}, False

    def bucket_exists(self, _bucket):
        return True

    def put_object(self, _bucket, key, data, length, content_type):
        if self.broken:
            raise OSError("storage down")
        self.objects[key] = data.read()

    def get_object(self, _bucket, key):
        data = self.objects[key]
        return SimpleNamespace(read=lambda: data, close=lambda: None, release_conn=lambda: None)

    def remove_object(self, _bucket, key):
        self.objects.pop(key, None)

    def list_objects(self, _bucket, prefix, recursive):
        old = datetime.now(timezone.utc) - timedelta(days=1)
        return [SimpleNamespace(object_name=k, last_modified=old) for k in self.objects if k.startswith(prefix)]


@pytest.fixture(autouse=True)
def storage(monkeypatch, no_rate_limit):
    fake = FakeMinio()
    monkeypatch.setattr(coredb, "minio_client", fake)
    photo.set_reader(lambda *_: ALL_READ)
    yield fake
    photo.set_reader(None)


def image(fmt="JPEG", size=(60, 40), **save):
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, fmt, **save)
    return buf.getvalue()


def files(*data):
    return [("files", (f"{i}.jpg", d, "image/jpeg")) for i, d in enumerate(data)]


async def _published(cls, **fields):
    async with coredb.async_session() as s:
        exam = ClassExam(class_id=uuid.UUID(cls["id"]), title="Đề giấy", subject="toan", term="cuoi_hk1",
                         status="published", paper_json=json.dumps({"items": ITEMS}),
                         published_at=datetime.now(timezone.utc), **fields)
        s.add(exam)
        await s.commit()
        return str(exam.id)


async def _setup(client, **fields):
    admin, teacher, cls, _ = await _school(client)
    pupil, student = await _pupil(client, cls)
    return SimpleNamespace(admin=admin, teacher=teacher, cls=cls, pupil=pupil, student=student,
                           exam=await _published(cls, **fields))


async def _hand_in(client, w, *data):
    res = await client.post(f"/api/school/exams/{w.exam}/photos", headers=w.pupil, files=files(*(data or (image(),))))
    assert res.status_code == 202, res.text
    await photo.drain()
    return (await client.get(f"/api/teacher/exams/{w.exam}/papers", headers=w.teacher)).json()[-1]


# --- photos ----------------------------------------------------------------------------------------------------------
def test_photo_is_turned_upright_reduced_and_stripped_of_metadata():
    exif = Image.Exif()
    exif[0x0112] = 6                       # rotate 90° to display
    exif[0x010F] = "SECRET-PHONE"
    exif.get_ifd(0x8825)[1] = "N"          # GPS
    raw = image(size=(4000, 2000), exif=exif)
    assert b"SECRET-PHONE" in raw
    out = photo.clean_photo(io.BytesIO(raw))
    with Image.open(io.BytesIO(out)) as img:
        assert img.format == "JPEG" and img.size == (800, 1600) and not img.getexif()
    assert b"SECRET-PHONE" not in out


@pytest.mark.parametrize("fmt", ["PNG", "WEBP"])
def test_other_photo_formats_are_accepted(fmt):
    assert photo.clean_photo(io.BytesIO(image(fmt)))[:2] == b"\xff\xd8"


def test_bad_photos_are_refused(monkeypatch):
    for data in (b"", b"%PDF-1.4 not a photo", image()[:200], image("GIF")):
        with pytest.raises(photo.PhotoError):
            photo.clean_photo(io.BytesIO(data))
    monkeypatch.setattr(photo, "MAX_PIXELS", 100)
    with pytest.raises(photo.PhotoError, match="lớn quá"):
        photo.clean_photo(io.BytesIO(image()))
    monkeypatch.setattr(photo, "MAX_PHOTO_BYTES", 10)
    with pytest.raises(photo.PhotoError, match="10 MB"):
        photo.clean_photo(io.BytesIO(image()))


# --- reading ---------------------------------------------------------------------------------------------------------
def test_prompt_never_contains_the_key_or_the_questions():
    changed = [{**it, "answer": a} for it, a in zip(ITEMS, (0, 99, [False, True]))]
    prompt = photo.build_prompt(ITEMS)
    assert prompt == photo.build_prompt(changed)
    assert "17" not in prompt and "BI-MAT" not in prompt and "3 + 4" not in prompt


def test_reading_keeps_only_valid_certain_and_consistent_answers():
    def read(*pages):
        return photo.merge(ITEMS, [photo.parse_reply(ITEMS, p) for p in pages])

    assert {k: v["value"] for k, v in read(ALL_READ).items()} == RIGHT
    unclear = {"value": None, "unclear": True}
    bad = read(reply((1, "D", False), (2, "1 7", False), (3, "Đ", False), (9, "A", False)))
    assert bad == {"1": unclear, "2": unclear, "3": unclear}
    assert read(reply((1, "B", True), (2, "", False)))["1"] == unclear
    # Two photos: one may miss a question the other shows, but a disagreement is left to the teacher.
    both = read(reply((1, "B", False), (2, "17", False)), reply((1, "", True), (2, "11", False)))
    assert both["1"] == {"value": 1, "unclear": False} and both["2"] == unclear
    for text in ("not json", "[]", '{"answers": 3}'):
        with pytest.raises(ValueError):
            photo.parse_reply(ITEMS, text)


MANY = [{"no": 1, "type": "dien_nhieu", "question": "Tính nhẩm:", "statements": ["31 + 4 = ?", "?, 8, ?"],
         "answer": [35, 7, 9], "points": 0.75, "level": "M1", "outcome": "T1.SO.04"}]


def test_reading_several_blanks_needs_every_number():
    prompt = photo.build_prompt(MANY)
    assert "3 ô trống" in prompt and "35" not in prompt and "31" not in prompt

    def read(*values):
        return photo.merge(MANY, [photo.parse_reply(MANY, reply((1, v, False))) for v in values])["1"]
    assert read("35, 7,9") == {"value": [35, 7, 9], "unclear": False}
    for bad in (["35,7"], ["35,,9"], ["35 7 9"], ["35,7,x"], [""], ["35,7,9", "35,1,9"]):
        assert read(*bad) == {"value": None, "unclear": True}, bad
    # The teacher may leave single blanks empty, but not type something else.
    assert photo.clean_answer(MANY[0], ["35", None, 9]) == [35, None, 9]
    for bad in ([35, "", 9], [35, 7], [35, "x", 9], [35, True, 9]):
        assert photo.clean_answer(MANY[0], bad) is None, bad


def test_vlm_request_with_and_without_schema():
    ollama = VLMExtractor(provider="ollama")
    _, body, _ = ollama._request("aGk=", "đọc", "image/jpeg", photo.ANSWER_SCHEMA)
    assert body["format"] == photo.ANSWER_SCHEMA and body["messages"][0]["content"] == "đọc"
    _, body, _ = ollama._request("aGk=")
    assert "format" not in body and body["messages"][0]["content"] == VLM_PROMPT
    _, body, _ = VLMExtractor(provider="openai")._request("aGk=", "đọc", "image/jpeg", photo.ANSWER_SCHEMA)
    assert body["response_format"] == {"type": "json_object"}
    assert body["messages"][0]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


# --- the whole flow --------------------------------------------------------------------------------------------------
async def test_paper_is_graded_only_after_the_teacher_confirms(app_client):
    w = await _setup(app_client)
    row = await _hand_in(app_client, w)
    assert row["status"] == "review" and row["unclear"] == 0 and row["student_id"] == w.student["id"]
    waiting = (await app_client.get(f"/api/school/exams/{w.exam}/photos", headers=w.pupil)).json()
    assert waiting == {"status": "review", "result": None}
    assert (await app_client.get("/api/school/exams", headers=w.pupil)).json()[0]["photo_status"] == "review"

    url = f"/api/teacher/exams/{w.exam}/papers/{row['id']}"
    detail = (await app_client.get(url, headers=w.teacher)).json()
    assert {k: v["value"] for k, v in detail["read"].items()} == RIGHT
    assert all("answer" not in it and "explanation" not in it for it in detail["items"])

    # The teacher corrects question 2, which the model misread.
    for incomplete in ({"1": 1, "2": 17}, {**RIGHT, "1": 7}, {**RIGHT, "3": [True, None]}):
        assert (await app_client.post(f"{url}/confirm", headers=w.teacher,
                                      json={"answers": incomplete})).status_code == 422
    done = await app_client.post(f"{url}/confirm", headers=w.teacher, json={"answers": {**RIGHT, "2": None}})
    assert done.status_code == 200 and done.json()["score"] == 7.0
    again = await app_client.post(f"{url}/confirm", headers=w.teacher, json={"answers": RIGHT})
    assert again.status_code == 409
    async with coredb.async_session() as s:
        attempts = (await s.execute(select(ClassExamAttempt))).scalars().all()
        paper_row = await s.get(ClassExamPaper, uuid.UUID(row["id"]))
        assert len(attempts) == 1 and attempts[0].submitted_at == paper_row.created_at
        assert (await s.get(User, uuid.UUID(w.student["id"]))).kid_stars == 2

    seen = (await app_client.get(f"/api/school/exams/{w.exam}/photos", headers=w.pupil)).json()
    assert seen["result"]["score"] == 7.0 and seen["result"]["items"][1]["correct"] is False
    stats = (await app_client.get(f"/api/teacher/exams/{w.exam}/stats", headers=w.teacher)).json()
    assert stats["summary"]["done"] == 1


async def test_stars_are_given_once_across_screen_and_paper(app_client):
    w = await _setup(app_client)
    res = await app_client.post(f"/api/school/exams/{w.exam}/submit", headers=w.pupil, json={"answers": RIGHT})
    assert res.json()["first"] is True
    row = await _hand_in(app_client, w)
    await app_client.post(f"/api/teacher/exams/{w.exam}/papers/{row['id']}/confirm", headers=w.teacher,
                          json={"answers": RIGHT})
    async with coredb.async_session() as s:
        assert (await s.get(User, uuid.UUID(w.student["id"]))).kid_stars == 3


@pytest.mark.parametrize("failure", ["timeout", "not json"])
async def test_teacher_can_type_the_answers_when_the_model_fails(app_client, failure):
    def reader(*_):
        if failure == "timeout":
            raise httpx.ReadTimeout("slow")
        return failure

    photo.set_reader(reader)
    w = await _setup(app_client)
    row = await _hand_in(app_client, w)
    assert row["status"] == "review" and row["unclear"] == 3 and "1/1" in row["job_error"]
    res = await app_client.post(f"/api/teacher/exams/{w.exam}/papers/{row['id']}/confirm", headers=w.teacher,
                                json={"answers": RIGHT})
    assert res.json()["score"] == 10.0


async def test_one_waiting_paper_and_a_returned_one_is_replaced(app_client, storage):
    w = await _setup(app_client)
    row = await _hand_in(app_client, w, image(), image())
    assert row["photos"] == 2 and len(storage.objects) == 2
    url = f"/api/school/exams/{w.exam}/photos"
    assert (await app_client.post(url, headers=w.pupil, files=files(image()))).status_code == 409
    base = f"/api/teacher/exams/{w.exam}/papers"
    assert (await app_client.post(f"{base}/{row['id']}/return", headers=w.teacher)).json()["status"] == "returned"
    assert (await app_client.post(f"{base}/{row['id']}/confirm", headers=w.teacher,
                                  json={"answers": RIGHT})).status_code == 409
    new = await _hand_in(app_client, w)
    papers = (await app_client.get(base, headers=w.teacher)).json()
    assert [p["id"] for p in papers] == [new["id"]] and len(storage.objects) == 1


async def test_the_database_refuses_a_second_waiting_paper(app_client):
    w = await _setup(app_client)
    await _hand_in(app_client, w)
    async with coredb.async_session() as s:
        s.add(ClassExamPaper(exam_id=uuid.UUID(w.exam), student_id=uuid.UUID(w.student["id"]), status="reading"))
        with pytest.raises(Exception, match="UNIQUE"):
            await s.commit()


async def test_uploads_are_checked(app_client, storage):
    w = await _setup(app_client)
    url = f"/api/school/exams/{w.exam}/photos"
    assert (await app_client.post(url, headers=w.pupil, files=files(b"hello"))).status_code == 422
    assert (await app_client.post(url, headers=w.pupil, files=files(*[image()] * 5))).status_code == 422
    big = {"content-length": str(photo.MAX_BODY_BYTES + 1), **w.pupil}
    assert (await app_client.post(url, headers=big, content=b"x")).status_code == 413
    storage.broken = True
    assert (await app_client.post(url, headers=w.pupil, files=files(image()))).status_code == 502
    assert storage.objects == {}
    assert (await app_client.get(url, headers=w.pupil)).json()["status"] is None


async def test_closed_test_takes_papers_from_the_teacher_only(app_client):
    w = await _setup(app_client, due_at=datetime.now(timezone.utc) - timedelta(hours=1))
    late = await app_client.post(f"/api/school/exams/{w.exam}/photos", headers=w.pupil, files=files(image()))
    assert late.status_code == 409
    url = f"/api/teacher/exams/{w.exam}/papers"
    res = await app_client.post(url, headers=w.teacher, files=files(image()), data={"student_id": w.student["id"]})
    assert res.status_code == 202, res.text
    await photo.drain()
    res = await app_client.post(url, headers=w.teacher, files=files(image()), data={"student_id": str(uuid.uuid4())})
    assert res.status_code == 404


async def test_photos_are_private_to_the_class_teacher(app_client):
    w = await _setup(app_client)
    row = await _hand_in(app_client, w)
    url = f"/api/teacher/exams/{w.exam}/papers/{row['id']}"
    mine = await app_client.get(f"{url}/photos/1", headers=w.teacher)
    assert mine.status_code == 200 and mine.headers["content-type"] == "image/jpeg"
    assert "no-store" in mine.headers["cache-control"]
    assert (await app_client.get(f"{url}/photos/2", headers=w.teacher)).status_code == 404

    other = await _register(app_client, "co_khac", role="Teacher")
    uid = (await app_client.get("/api/auth/me", headers=other)).json()["id"]
    res = await app_client.post("/api/admin/school/classes", headers=w.admin,
                                json={"name": "1B", "grade": 1, "teacher_id": uid})
    assert res.status_code == 201, res.text
    for path in (url, f"{url}/photos/1", f"/api/teacher/exams/{w.exam}/papers"):
        assert (await app_client.get(path, headers=other)).status_code == 404
        assert (await app_client.get(path, headers=w.pupil)).status_code == 403
    assert (await app_client.post(f"{url}/confirm", headers=other, json={"answers": RIGHT})).status_code == 404


@pytest.mark.parametrize("what", ["exam", "pupil"])
async def test_deleting_a_test_or_a_pupil_deletes_the_photos(app_client, storage, what):
    w = await _setup(app_client)
    await _hand_in(app_client, w)
    url, who = ((f"/api/teacher/exams/{w.exam}", w.teacher) if what == "exam" else
                (f"/api/admin/school/students/{w.student['id']}", w.admin))
    assert (await app_client.delete(url, headers=who)).status_code == 204
    assert storage.objects == {}
    async with coredb.async_session() as s:
        assert (await s.execute(select(ClassExamPaper))).first() is None


async def test_purge_removes_old_and_orphaned_photos_only(app_client, storage):
    w = await _setup(app_client)
    row = await _hand_in(app_client, w)
    storage.objects[f"{photo.PREFIX}x/y/1.jpg"] = b"orphan"
    storage.objects["documents/book.pdf"] = b"a document"
    assert await photo.purge() == 1 and len(storage.objects) == 2
    await app_client.post(f"/api/teacher/exams/{w.exam}/papers/{row['id']}/confirm", headers=w.teacher,
                          json={"answers": RIGHT})
    later = datetime.now(timezone.utc) + timedelta(days=settings.school_photo_retention_days + 1)
    assert await photo.purge(later) == 1 and list(storage.objects) == ["documents/book.pdf"]
    papers = (await app_client.get(f"/api/teacher/exams/{w.exam}/papers", headers=w.teacher)).json()
    assert papers[0]["photos"] == 0 and papers[0]["score"] == 10.0


async def test_interrupted_reading_starts_again_and_manual_confirmation_wins(app_client):
    w = await _setup(app_client)
    row = await _hand_in(app_client, w)

    async def set_reading():
        async with coredb.async_session() as s:
            p = await s.get(ClassExamPaper, uuid.UUID(row["id"]))
            p.status, p.read_json = "reading", "{}"
            await s.commit()
            return await photo.recover_interrupted(s)

    assert await set_reading() == 1
    await photo.drain()
    papers = (await app_client.get(f"/api/teacher/exams/{w.exam}/papers", headers=w.teacher)).json()
    assert papers[0]["status"] == "review"

    # The teacher does not have to wait for a slow model.
    async with coredb.async_session() as s:
        (await s.get(ClassExamPaper, uuid.UUID(row["id"]))).status = "reading"
        await s.commit()
    res = await app_client.post(f"/api/teacher/exams/{w.exam}/papers/{row['id']}/confirm", headers=w.teacher,
                                json={"answers": RIGHT})
    assert res.json()["status"] == "graded"
    photo.submit(uuid.UUID(row["id"]))
    await photo.drain()
    papers = (await app_client.get(f"/api/teacher/exams/{w.exam}/papers", headers=w.teacher)).json()
    assert papers[0]["status"] == "graded"
