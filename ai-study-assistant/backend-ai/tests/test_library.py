"""Shared textbook library: admin upload, per-grade/series visibility, search scope, lesson tagging, citations."""
import json
import sys
import types
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pytest

import app.api.endpoints.chat as chat_module
import app.api.endpoints.documents as docs_module
import app.core.database as coredb
import app.rag.vector_store as vectors
from app.api.security.rate_limiter import limiter
from app.config import settings
from app.kids import library
from app.kids.moderation import REPLIES
from app.kids.prompts import UNSAFE_OUTPUT_REPLY
from app.models.models import Document, QuizAttempt, User
from app.rag.ingestion import extract_and_chunk
from app.rag.semantic_cache import SemanticCache
from app.worker.celery_app import PRIORITY_LIBRARY, PRIORITY_PERSONAL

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
    class _Calls(list):
        priorities: list

    calls, priorities = _Calls(), []

    class FakeMinio:
        def bucket_exists(self, *a, **k):
            return True

        def make_bucket(self, *a, **k):
            pass

        def put_object(self, *a, **k):
            pass

    monkeypatch.setattr(docs_module, "minio_client", FakeMinio())
    monkeypatch.setattr(docs_module, "task_process_document",
                        types.SimpleNamespace(apply_async=lambda args=(), kwargs=None, **opts: (
                            calls.append((tuple(args), kwargs or {})), priorities.append(opts.get("priority")))))
    calls.priorities = priorities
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
        async with coredb.async_session() as s:
            user = await s.get(User, uuid.UUID(uid))
            user.role = "Admin"
            await s.commit()
    return headers, uid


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
    (args, kwargs), = queued
    assert kwargs["library_meta"] == {"grade": 2, "subject": "toan", "series": "ket_noi"}
    assert queued.priorities == [PRIORITY_LIBRARY]  # textbooks jump ahead of personal uploads
    async with coredb.async_session() as s:
        doc = await s.get(Document, uuid.UUID(res.json()["document_id"]))
    assert doc.is_library and doc.grade_level == 2 and doc.subject == "toan"
    # Not mixed into the admin's personal document list.
    assert (await app_client.get("/api/documents", headers=headers)).json() == []


async def test_series_defaults_to_shared(app_client, queued):
    headers, _ = await _register(app_client, "admin", admin=True)
    res = await _upload(app_client, headers, library_book="true", grade_level=3, subject="tieng_viet")
    assert res.status_code == 201
    assert queued[0][1]["library_meta"]["series"] == library.SHARED_SERIES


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
    (args, kwargs), = queued
    assert kwargs == {} and len(args) == 4          # same call as before the library existed
    assert queued.priorities == [PRIORITY_PERSONAL]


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


async def test_profile_textbook_series_validation(app_client):
    headers, _ = await _register(app_client, "kid", grade=1)
    assert (await app_client.patch("/api/auth/me", headers=headers,
                                   json={"textbook_series": "canh_dieu"})).json()["textbook_series"] == "canh_dieu"
    assert (await app_client.patch("/api/auth/me", headers=headers,
                                   json={"textbook_series": "nope"})).status_code == 422
    assert (await app_client.patch("/api/auth/me", headers=headers,
                                   json={"textbook_series": library.SHARED_SERIES})).status_code == 422


# --- Search scope ------------------------------------------------------------------------------------------------

def test_scope_for():
    adult = types.SimpleNamespace(grade_level=None, textbook_series=None)
    kid = types.SimpleNamespace(grade_level=2, textbook_series="ket_noi")
    kid_any = types.SimpleNamespace(grade_level=2, textbook_series="bogus")
    assert library.scope_for(adult) is None
    assert library.scope_for(kid) == library.LibraryScope(2, "ket_noi")
    assert library.scope_for(kid).allowed_series() == ["ket_noi", library.SHARED_SERIES]
    assert library.scope_for(kid_any).allowed_series() is None


def test_library_filter_structure(monkeypatch):
    models = sys.modules["qdrant_client.http.models"]
    monkeypatch.setattr(models, "Filter", lambda **k: ("filter", k), raising=False)
    monkeypatch.setattr(models, "FieldCondition", lambda key, match: (key, match), raising=False)
    monkeypatch.setattr(models, "MatchValue", lambda value: ("eq", value), raising=False)
    monkeypatch.setattr(models, "MatchAny", lambda any: ("any", tuple(any)), raising=False)
    monkeypatch.setattr(models, "PayloadField", lambda key: key, raising=False)
    monkeypatch.setattr(models, "IsEmptyCondition", lambda is_empty: ("empty", is_empty), raising=False)
    from app.rag.vector_store import library_filter

    kind, body = library_filter(library.LibraryScope(2, "ket_noi"))

    assert kind == "filter"
    assert body["must"] == [
        ("library", ("eq", True)), ("grade", ("eq", 2)),
        ("filter", {"should": [("series", ("any", ("ket_noi", library.SHARED_SERIES))), ("empty", "series")]}),
    ]
    assert library_filter(library.LibraryScope(2))[1]["must"][-1] == ("grade", ("eq", 2))


async def test_chat_searches_library_for_learners_only(app_client, monkeypatch):
    seen = []

    def fake_search(**kwargs):
        seen.append(kwargs.get("library"))
        return []

    monkeypatch.setattr(chat_module.vector_store, "search_similar_chunks", fake_search)
    kid, _ = await _register(app_client, "kid", grade=3, series="chan_troi")
    adult, _ = await _register(app_client, "adult")

    await app_client.post("/api/chat/query/stream", headers=kid, json={"question": "Phép nhân là gì?"})
    await app_client.post("/api/chat/query", headers=adult, json={"question": "What is a class?"})

    assert seen == [library.LibraryScope(3, "chan_troi"), None]


def _matches(condition, payload):
    """Evaluate the subset of Qdrant conditions used by the real search code."""
    if "key" in condition:
        value = payload.get(condition["key"])
        match = condition["match"]
        return value in match["any"] if "any" in match else value == match["value"]
    if "is_empty" in condition:
        return payload.get(condition["is_empty"]["key"]) is None
    return (
        all(_matches(c, payload) for c in condition.get("must", []))
        and not any(_matches(c, payload) for c in condition.get("must_not", []))
        and ("should" not in condition or any(_matches(c, payload) for c in condition["should"]))
    )


@pytest.fixture
def search_index(monkeypatch):
    payloads = []

    def query_batch_points(*, collection_name, requests):
        return [types.SimpleNamespace(points=[
            types.SimpleNamespace(id=i, score=0.9, payload=payload)
            for i, payload in enumerate(payloads) if _matches(request["filter"], payload)
        ]) for request in requests]

    models = sys.modules["qdrant_client.http.models"]
    for name in ("FieldCondition", "Filter", "MatchAny", "MatchValue", "QueryRequest", "SparseVector",
                 "PayloadField", "IsEmptyCondition"):
        monkeypatch.setattr(models, name, dict, raising=False)
    monkeypatch.setattr(vectors.vector_store, "_ensure_collection", lambda: None)
    monkeypatch.setattr(vectors.vector_store, "_client", types.SimpleNamespace(query_batch_points=query_batch_points))
    monkeypatch.setattr(vectors, "embed_query", lambda _: np.array([1.0]))
    monkeypatch.setattr(vectors, "_get_reranker", lambda: None)
    monkeypatch.setattr(settings, "kg_enabled", False)
    return payloads


@pytest.fixture
async def grade6_library(app_client, queued, search_index):
    parent, parent_id = await _register(app_client, "grade6parent", admin=True)
    child = await app_client.post("/api/family/children", headers=parent, json={
        "name": "An", "grade_level": 6, "textbook_series": "ket_noi", "pin": "1234",
    })
    assert child.status_code == 201, child.text
    child_path = f"/api/family/children/{child.json()['id']}"
    session = await app_client.post(f"{child_path}/session", headers=parent)
    assert session.status_code == 200, session.text
    learner = {"Authorization": f"Bearer {session.json()['access_token']}"}
    _, outsider = await _register(app_client, "outsider")

    upload = await app_client.post("/api/documents/upload", headers=parent,
        files={"file": (MATH_SAMPLE.name, MATH_SAMPLE.read_bytes(), "text/markdown")},
        data={"library_book": "true", "grade_level": "6", "subject": "toan", "textbook_series": "ket_noi"})
    assert upload.status_code == 201, upload.text
    sample_id = upload.json()["document_id"]
    (args, kwargs), = queued
    assert args[0] == sample_id
    meta = kwargs["library_meta"]
    assert meta == {"grade": 6, "subject": "toan", "series": "ket_noi"}
    chunks = extract_and_chunk(str(MATH_SAMPLE), "text/markdown")
    for chunk in chunks:
        search_index.append({
            "document_id": sample_id, "owner_id": parent_id, "content": chunk.content,
            "chunk_index": chunk.chunk_index, "section_title": chunk.section_title, **chunk.extra,
            **library.payload_for(meta["grade"], meta["subject"], meta["series"]),
        })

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
            payload = {"document_id": str(doc.id), "owner_id": owner, "content": label, "chunk_index": 0}
            if grade:
                payload.update(library=True, grade=grade)
                if series:
                    payload["series"] = series
            search_index.append(payload)
        await db.commit()
    return learner, parent, child_path, ids


async def test_grade6_library_listing_and_source_permissions(app_client, grade6_library, monkeypatch):
    learner, parent, child_path, ids = grade6_library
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

    me = await app_client.get("/api/auth/me", headers=learner)
    assert me.json()["is_child"] and me.json()["grade_level"] == 6
    assert (await app_client.patch("/api/auth/me", headers=learner, json={"grade_level": 7})).status_code == 403
    assert (await app_client.patch(child_path, headers=parent, json={"textbook_series": "chan_troi"})).status_code == 200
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
    learner, _, _, ids = grade6_library
    prompts = []
    answer = MATH_ANSWER

    def generate(prompt, system_prompt, **kwargs):
        prompts.append((prompt, system_prompt))
        return answer

    def generate_stream(prompt, system_prompt):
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

    learner, parent, child_path, ids = grade6_library
    cache = SemanticCache(embed_fn=lambda _: np.array([1.0]), fingerprint_fn=lambda: "test-grade6",
                          client_factory=fakeredis.FakeAsyncRedis)
    monkeypatch.setattr(settings, "semantic_cache_enabled", True)
    monkeypatch.setattr(chat_module, "semantic_cache", cache)
    monkeypatch.setattr(chat_module.llm_engine, "stream_rag_response",
                        lambda *args: iter([{"token": MATH_ANSWER}, {"done": True}]))

    async def ask():
        return _chat_result(await app_client.post("/api/chat/query/stream", headers=learner, json={
            "question": MATH_QUESTION, "top_k": 20,
        }), stream=True)

    assert any(c["document_id"] == ids["sample"] for c in (await ask())["citations"])
    assert (await ask())["cached"] is True
    assert (await app_client.patch(child_path, headers=parent, json={"textbook_series": "chan_troi"})).status_code == 200
    result = await ask()
    assert result["cached"] is False
    assert {c["document_id"] for c in result["citations"]} == {ids[k] for k in ("shared", "legacy", "family", "other_series")}


async def test_grade6_quiz_uses_scope_grade_and_server_difficulty(app_client, grade6_library, monkeypatch):
    learner, _, _, ids = grade6_library
    prompts = []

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

@dataclass
class _Chunk:
    content: str
    page_number: int = None
    chunk_index: int = 0
    slide_number: int = None
    section_title: str = None
    extra: dict = field(default_factory=dict)


def test_tag_lessons_skips_toc_and_exercises():
    pages = [
        "Mục lục\nBài 1. Các số từ 0 đến 10\nBài 2. Nhiều hơn, ít hơn",   # table of contents
        "Bài 1. Các số từ 0 đến 10\nĐếm số quả táo.",
        "Luyện tập\nBài 1: Tính\nBài 2: Điền số",                          # exercises inside lesson 1
        "Chủ đề 2\nBài 2. Nhiều hơn, ít hơn\nSo sánh hai nhóm.",
        "Bài 3. Phép cộng\nGộp lại.",
    ]
    chunks = [_Chunk(content=p, page_number=i + 1, chunk_index=i) for i, p in enumerate(pages)]
    chunks.append(_Chunk(content="tóm tắt", page_number=5, chunk_index=99, extra={"is_summary": True}))

    library.tag_lessons(chunks)

    assert [c.extra.get("lesson") for c in chunks] == [None, "1", "1", "2", "3", "3"]
    assert chunks[4].extra["lesson_title"] == "Phép cộng"


def test_citation_label_includes_lesson():
    hit = {"page_number": 34, "lesson": "12", "lesson_title": "Phép cộng có nhớ"}
    assert chat_module._citation_label(hit, 0) == "Bài 12 – Phép cộng có nhớ, Page 34"
    assert chat_module._citation_label({"page_number": 3}, 0) == "Page 3"          # unchanged without a lesson
    assert chat_module._citation_label({"lesson": "4"}, 0) == "Bài 4"
