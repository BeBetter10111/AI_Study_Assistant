"""Shared textbook library: admin upload, per-grade/series visibility, search scope, lesson tagging, citations."""
import json
import types
import uuid
from pathlib import Path

import numpy as np
import pytest
from asa_common.index_contracts import COMMAND_TASK, Command
from asa_common.index_queue import PRIORITY_LIBRARY, PRIORITY_PERSONAL
from asa_common.moderation import REPLIES
from asa_common.principal import Principal
from asa_common.rate_limiter import limiter
from asa_common.testing import FakeIdentity
from sqlalchemy import select

import app.api.endpoints.chat as chat_module
import app.api.endpoints.documents as docs_module
import app.core.database as coredb
from app.config import settings
from app.document_index import catalog, client
from app.kids import library
from app.kids.prompts import UNSAFE_OUTPUT_REPLY
from app.models import Document, DocumentIndexOutbox, QuizAttempt
from app.rag.semantic_cache import SemanticCache
from tests.fakes import searching

PW = "firstpassword1"
PDF = b"%PDF-1.4 textbook"
MATH_SAMPLE = Path(__file__).resolve().parents[1] / "eval" / "toan-lop-6-phan-so.md"
MATH_QUESTION = "Quy tắc nhận biết hai phân số bằng nhau là gì?"
MATH_ANSWER = "Hai phân số bằng nhau khi hai tích nhân chéo bằng nhau. [1]"


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)
    monkeypatch.setattr(settings, "semantic_cache_enabled", False)


@pytest.fixture
def queued(monkeypatch):
    calls = []
    monkeypatch.setattr(docs_module, "_store_object", lambda *a: None)
    monkeypatch.setattr(catalog, "publish", lambda name, payload, priority: calls.append((name, priority)))
    return calls


async def _register(client, name, grade=None, series=None, admin=False):
    res = await client.post("/api/auth/register",
                            json={"username": name, "email": f"{name}@example.com", "password": PW})
    assert res.status_code == 201, res.text
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    changes = {k: v for k, v in (("grade_level", grade), ("textbook_series", series)) if v is not None}
    if changes:
        res = await client.patch("/api/auth/me", headers=headers, json=changes)
        assert res.status_code == 200, res.text
    uid = (await client.get("/api/auth/me", headers=headers)).json()["id"]
    if admin:
        FakeIdentity.current.named(name).role = "Admin"
    return headers, uid


def _principal(uid) -> Principal:
    fake = FakeIdentity.current
    return Principal.model_validate(fake.principal(fake.users[uuid.UUID(uid)]))


async def _command() -> Command:
    """What the upload asked the document index to do."""
    async with coredb.async_session() as s:
        return Command.model_validate((await s.scalars(select(DocumentIndexOutbox))).one().command)


async def _book(owner_uid, grade, series="ket_noi", subject="toan", status="embedded", name=None):
    async with coredb.async_session() as s:
        doc = Document(owner_id=uuid.UUID(owner_uid), filename=name or f"Toan {grade} {series}.pdf",
                       status=status, is_library=True, grade_level=grade, subject=subject,
                       textbook_series=series)
        s.add(doc)
        await s.commit()
        return str(doc.id)


def _upload(client, headers, **form):
    return client.post("/api/documents/upload", headers=headers,
                       files={"file": ("toan2.pdf", PDF, "application/pdf")},
                       data={k: str(v) for k, v in form.items()})


# --- Admin upload ------------------------------------------------------------------------------------------------

async def test_admin_uploads_textbook_with_metadata(app_client, queued):
    headers, _ = await _register(app_client, "admin", admin=True)

    res = await _upload(app_client, headers, library_book="true", grade_level=2, subject="toan",
                        textbook_series="ket_noi")

    assert res.status_code == 201, res.text
    assert (await _command()).library.model_dump() == {"grade": 2, "subject": "toan", "series": "ket_noi"}
    await catalog.dispatch_once()
    assert [p for name, p in queued if name == COMMAND_TASK] == [PRIORITY_LIBRARY]  # textbooks jump ahead of personal uploads
    async with coredb.async_session() as s:
        doc = await s.get(Document, uuid.UUID(res.json()["document_id"]))
    assert doc.is_library and doc.grade_level == 2 and doc.subject == "toan"
    # Not mixed into the admin's personal document list.
    assert (await app_client.get("/api/documents", headers=headers)).json() == []


async def test_series_defaults_to_shared(app_client, queued):
    headers, _ = await _register(app_client, "admin", admin=True)
    res = await _upload(app_client, headers, library_book="true", grade_level=3, subject="tieng_viet")
    assert res.status_code == 201
    assert (await _command()).library.series == library.SHARED_SERIES


async def test_non_admin_cannot_upload_textbook(app_client, queued):
    headers, _ = await _register(app_client, "teacher")
    res = await _upload(app_client, headers, library_book="true", grade_level=2, subject="toan")
    assert res.status_code == 403
    assert queued == []


@pytest.mark.parametrize("form", [
    {"grade_level": 0, "subject": "toan"},
    {"grade_level": 2, "subject": "alchemy"},
    {"grade_level": 2, "subject": "toan", "textbook_series": "unknown"},
    {"subject": "toan"},
])
async def test_textbook_metadata_is_validated(app_client, queued, form):
    headers, _ = await _register(app_client, "admin", admin=True)
    res = await _upload(app_client, headers, library_book="true", **form)
    assert res.status_code == 422
    assert queued == []


async def test_personal_upload_unchanged(app_client, queued):
    headers, _ = await _register(app_client, "adult")
    res = await _upload(app_client, headers)
    assert res.status_code == 201
    assert (await _command()).library is None
    await catalog.dispatch_once()
    assert [p for name, p in queued if name == COMMAND_TASK] == [PRIORITY_PERSONAL]


# --- Visibility --------------------------------------------------------------------------------------------------

async def test_library_listing_by_grade_and_series(app_client):
    admin_headers, admin_uid = await _register(app_client, "admin", admin=True)
    g2_kn = await _book(admin_uid, 2, "ket_noi")
    g2_ct = await _book(admin_uid, 2, "chan_troi")
    g2_shared = await _book(admin_uid, 2, library.SHARED_SERIES)
    await _book(admin_uid, 3, "ket_noi")
    await _book(admin_uid, 2, "ket_noi", status="pending", name="not ready.pdf")

    kid_kn, _ = await _register(app_client, "kid_kn", grade=2, series="ket_noi")
    kid_any, _ = await _register(app_client, "kid_any", grade=2)
    adult, _ = await _register(app_client, "adult")

    ids = lambda r: {d["id"] for d in r.json()}  # noqa: E731
    assert ids(await app_client.get("/api/documents/library", headers=kid_kn)) == {g2_kn, g2_shared}
    assert ids(await app_client.get("/api/documents/library", headers=kid_any)) == {g2_kn, g2_ct, g2_shared}
    assert (await app_client.get("/api/documents/library", headers=adult)).json() == []
    assert len((await app_client.get("/api/documents/library", headers=admin_headers)).json()) == 5


async def test_learner_can_open_conversation_on_textbook_of_their_grade(app_client):
    _, admin_uid = await _register(app_client, "admin", admin=True)
    book = await _book(admin_uid, 2)
    kid2, _ = await _register(app_client, "kid2", grade=2)
    kid4, _ = await _register(app_client, "kid4", grade=4)
    adult, _ = await _register(app_client, "adult")

    assert (await app_client.post("/api/conversations", headers=kid2, json={"document_id": book})).status_code in (200, 201)
    assert (await app_client.post("/api/conversations", headers=kid4, json={"document_id": book})).status_code == 404
    assert (await app_client.post("/api/conversations", headers=adult, json={"document_id": book})).status_code == 404
    assert (await app_client.get(f"/api/documents/{book}/status", headers=kid2)).status_code == 200
    assert (await app_client.get(f"/api/documents/{book}/status", headers=kid4)).status_code == 404


async def test_learner_cannot_delete_textbook(app_client):
    _, admin_uid = await _register(app_client, "admin", admin=True)
    book = await _book(admin_uid, 2)
    kid2, _ = await _register(app_client, "kid2", grade=2)
    assert (await app_client.delete(f"/api/documents/{book}", headers=kid2)).status_code == 404


# --- Search scope ------------------------------------------------------------------------------------------------

def test_scope_for():
    adult = types.SimpleNamespace(grade_level=None, textbook_series=None)
    kid = types.SimpleNamespace(grade_level=2, textbook_series="ket_noi")
    kid_any = types.SimpleNamespace(grade_level=2, textbook_series="bogus")
    assert library.scope_for(adult) is None
    assert library.scope_for(kid) == library.LibraryScope(2, "ket_noi")
    assert library.scope_for(kid).allowed_series() == ["ket_noi", library.SHARED_SERIES]
    assert library.scope_for(kid_any).allowed_series() is None


async def test_chat_searches_library_for_learners_only(app_client, monkeypatch):
    seen = []

    def fake_search(**kwargs):
        seen.append(library.scope_for(kwargs["user"]))
        return []

    searching(monkeypatch, fake_search)
    kid, _ = await _register(app_client, "kid", grade=3, series="chan_troi")
    adult, _ = await _register(app_client, "adult")

    await app_client.post("/api/chat/query/stream", headers=kid, json={"question": "Phép nhân là gì?"})
    await app_client.post("/api/chat/query", headers=adult, json={"question": "What is a class?"})

    assert seen == [library.LibraryScope(3, "chan_troi"), None]


@pytest.fixture
def search_index(monkeypatch):
    """The document index: every passage of the documents a request names."""
    passages = []

    async def call(path, request):
        assert path == "/v1/search"
        wanted = {str(ref.document_id): ref.revision for ref in request.documents}
        return {"hits": [{**p, "score": 0.9} for p in passages if wanted.get(p["document_id"]) == p["index_revision"]]}

    monkeypatch.setattr(client, "_call", call)
    monkeypatch.setattr(settings, "kg_enabled", False)
    return passages


@pytest.fixture
async def grade6_library(app_client, accounts, queued, search_index):
    parent, parent_id = await _register(app_client, "grade6parent", admin=True)
    child = accounts.add("an", full_name="An", grade_level=6, textbook_series="ket_noi",
                         parent_id=uuid.UUID(parent_id))
    learner = accounts.headers(child)
    _, outsider = await _register(app_client, "outsider")

    upload = await app_client.post("/api/documents/upload", headers=parent,
        files={"file": (MATH_SAMPLE.name, MATH_SAMPLE.read_bytes(), "text/markdown")},
        data={"library_book": "true", "grade_level": "6", "subject": "toan", "textbook_series": "ket_noi"})
    assert upload.status_code == 201, upload.text
    sample_id = upload.json()["document_id"]
    assert str((await _command()).document_id) == sample_id
    heading, content = MATH_SAMPLE.read_text(encoding="utf-8").split("\n", 1)
    search_index.append({"document_id": sample_id, "index_revision": 1, "content": content, "chunk_index": 0,
                         "section_title": heading.removeprefix("# ")})

    ids = {"sample": sample_id}
    async with coredb.async_session() as db:
        sample = await db.get(Document, uuid.UUID(sample_id))
        sample.status = "embedded"
        for label, owner, grade, series in [
            ("shared", outsider, 6, "chung"), ("legacy", outsider, 6, None),
            ("other_series", parent_id, 6, "chan_troi"), ("other_grade", parent_id, 5, "ket_noi"),
            ("family", parent_id, None, None), ("private", outsider, None, None),
        ]:
            doc = Document(owner_id=uuid.UUID(owner), filename=f"{label}.md", storage_path=f"{label}.md",
                           status="embedded", is_library=grade is not None, grade_level=grade,
                           subject="toan" if grade else None, textbook_series=series)
            db.add(doc)
            await db.flush()
            ids[label] = str(doc.id)
            search_index.append({"document_id": str(doc.id), "index_revision": 0, "content": label, "chunk_index": 0})
        await db.commit()
    return learner, child, ids


async def test_grade6_library_listing_and_source_permissions(app_client, grade6_library, monkeypatch):
    learner, child, ids = grade6_library
    original = MATH_SAMPLE.read_bytes()
    closed = []
    opened = []

    def get_object(bucket, path):
        opened.append(path)
        return types.SimpleNamespace(stream=lambda _: iter([original]), close=lambda: closed.append("closed"),
                                     release_conn=lambda: closed.append("released"))

    monkeypatch.setattr(docs_module, "minio_client", types.SimpleNamespace(get_object=get_object))
    listed = await app_client.get("/api/documents/library", headers=learner)
    assert {doc["id"] for doc in listed.json()} == {ids[k] for k in ("sample", "shared", "legacy")}
    personal = await app_client.get("/api/documents", headers=learner)
    assert [doc["id"] for doc in personal.json()] == [ids["family"]]

    for key, status in [("sample", 200), ("family", 200), ("shared", 200), ("legacy", 200),
                        ("other_series", 404), ("other_grade", 404), ("private", 404)]:
        path = f"/api/documents/{ids[key]}"
        assert (await app_client.get(f"{path}/status", headers=learner)).status_code == status
        source = await app_client.get(f"{path}/file", headers=learner)
        assert source.status_code == status, source.text
        if status == 200:
            assert source.content == original
            assert source.headers["cache-control"] == "private, no-store"
    assert len(opened) == 4 and closed == ["closed", "released"] * 4

    child.textbook_series = "chan_troi"   # the school changed the child's textbooks
    assert (await app_client.get(f"/api/documents/{ids['sample']}/file", headers=learner)).status_code == 404
    assert len(opened) == 4


def _chat_result(response, stream):
    assert response.status_code == 200, response.text
    if not stream:
        return response.json()
    events = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:")]
    assert events[-1]["type"] == "result", events[-1]
    assert all(event["type"] != "token" for event in events)
    return events[-1]["data"]


@pytest.mark.parametrize("stream", [False, True])
async def test_grade6_chat_scope_source_and_safety(app_client, grade6_library, monkeypatch, stream):
    learner, _, ids = grade6_library
    prompts = []
    answer = MATH_ANSWER

    def generate(prompt, system_prompt, **kwargs):
        prompts.append((prompt, system_prompt))
        return answer

    def generate_stream(prompt, system_prompt, **kwargs):
        yield {"token": generate(prompt, system_prompt)}
        yield {"done": True}

    monkeypatch.setattr(chat_module.llm_engine, "generate_rag_response", generate)
    monkeypatch.setattr(chat_module.llm_engine, "stream_rag_response", generate_stream)

    async def ask(question=MATH_QUESTION, **kwargs):
        res = await app_client.post("/api/chat/query/stream" if stream else "/api/chat/query", headers=learner,
                                    json={"question": question, "top_k": 20, **kwargs})
        return _chat_result(res, stream)

    result = await ask(document_id=ids["sample"])
    assert result["answer"] == MATH_ANSWER
    assert result["citations"][0]["document_id"] == ids["sample"]
    assert "Bài 1. Phân số bằng nhau" == result["citations"][0]["section_title"]
    assert "3 × 15" in prompts[-1][0] and "lớp 6" in prompts[-1][1] and "THCS" in prompts[-1][1]
    assert {c["document_id"] for c in (await ask())["citations"]} == {
        ids[k] for k in ("sample", "shared", "legacy", "family")
    }
    count = len(prompts)
    for key in ("other_series", "other_grade", "private"):
        assert (await ask(document_id=ids[key]))["citations"] == []
    flagged = await ask(question="Email của em là an@example.com", document_id=ids["sample"])
    assert flagged["intent"] == "safety" and flagged["answer"] == REPLIES["personal_info"]
    assert len(prompts) == count

    answer = "xem phim sex"
    assert (await ask(document_id=ids["sample"]))["answer"] == UNSAFE_OUTPUT_REPLY


async def test_grade6_cache_does_not_follow_learner_to_another_series(app_client, grade6_library, monkeypatch):
    import fakeredis

    learner, child, ids = grade6_library
    cache = SemanticCache(embed_fn=lambda _: np.array([1.0]), fingerprint_fn=lambda: "test-grade6",
                          client_factory=fakeredis.FakeAsyncRedis)
    monkeypatch.setattr(settings, "semantic_cache_enabled", True)
    monkeypatch.setattr(chat_module, "semantic_cache", cache)
    monkeypatch.setattr(chat_module.llm_engine, "stream_rag_response",
                        lambda *args, **kwargs: iter([{"token": MATH_ANSWER}, {"done": True}]))

    async def ask():
        return _chat_result(await app_client.post("/api/chat/query/stream", headers=learner, json={
            "question": MATH_QUESTION, "top_k": 20,
        }), stream=True)

    assert any(c["document_id"] == ids["sample"] for c in (await ask())["citations"])
    assert (await ask())["cached"] is True
    child.textbook_series = "chan_troi"   # the school changed the child's textbooks
    result = await ask()
    assert result["cached"] is False
    assert {c["document_id"] for c in result["citations"]} == {ids[k] for k in ("shared", "legacy", "family", "other_series")}


async def test_grade6_quiz_uses_scope_grade_and_server_difficulty(app_client, grade6_library, monkeypatch):
    learner, _, ids = grade6_library
    prompts = []
    # The next level is a random draw (Thompson sampling, tests/test_bandit.py): keep it where it is.
    monkeypatch.setattr("app.rl.bandit.choose", lambda belief, current, *a, **k: current)

    def generate(prompt, schema_class):
        prompts.append(prompt)
        return {"topic": "Phân số", "questions": [{
            "question": "Phân số nào bằng 3/5?", "options": ["9/15", "9/5"], "correct_index": 0,
            "explanation": "Hai tích nhân chéo đều bằng 45.",
        }]}

    monkeypatch.setattr(chat_module.llm_engine, "generate_structured_output", generate)
    payload = {"topic": "Phân số bằng nhau", "num_questions": 1, "difficulty": "hard"}
    for key in ("private", "other_grade", "other_series"):
        denied = await app_client.post("/api/quiz/generate", headers=learner, json={**payload, "document_id": ids[key]})
        assert denied.status_code == 404
    assert prompts == []

    quiz = await app_client.post("/api/quiz/generate", headers=learner, json={**payload, "document_id": ids["sample"]})
    assert quiz.status_code == 200, quiz.text
    assert quiz.json()["difficulty"] == "easy"
    assert all(fragment in prompts[0] for fragment in ("grade 6", "THCS", "EASY", "3 × 15"))

    submit_path = f"/api/quiz/{quiz.json()['quiz_id']}/submit"
    submission = {"is_correct": True, "response_time_s": 8}
    assert (await app_client.post(submit_path, headers=learner,
                                 json={**submission, "document_id": ids["other_series"]})).status_code == 404
    result = await app_client.post(submit_path, headers=learner, json={**submission, "document_id": ids["sample"]})
    assert result.status_code == 200, result.text
    assert result.json()["next_difficulty"] == "easy"
    async with coredb.async_session() as db:
        attempt = await db.get(QuizAttempt, uuid.UUID(result.json()["attempt_id"]))
        assert str(attempt.document_id) == ids["sample"] and attempt.is_correct


# --- Lessons & citations -----------------------------------------------------------------------------------------

def test_citation_label_includes_lesson():
    hit = {"page_number": 34, "lesson": "12", "lesson_title": "Phép cộng có nhớ"}
    assert chat_module._citation_label(hit, 0) == "Bài 12 – Phép cộng có nhớ, Page 34"
    assert chat_module._citation_label({"page_number": 3}, 0) == "Page 3"          # unchanged without a lesson
    assert chat_module._citation_label({"lesson": "4"}, 0) == "Bài 4"
