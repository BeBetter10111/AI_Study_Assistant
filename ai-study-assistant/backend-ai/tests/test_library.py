"""Shared textbook library: admin upload, per-grade/series visibility, search scope, lesson tagging, citations."""
import sys
import types
import uuid
from dataclasses import dataclass, field

import pytest

import app.api.endpoints.chat as chat_module
import app.api.endpoints.documents as docs_module
import app.core.database as coredb
from app.api.security.rate_limiter import limiter
from app.config import settings
from app.kids import library
from app.models.models import Document, User
from app.worker.celery_app import PRIORITY_LIBRARY, PRIORITY_PERSONAL

PW = "firstpassword1"
PDF = b"%PDF-1.4 textbook"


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
    from app.rag.vector_store import library_filter

    kind, body = library_filter(library.LibraryScope(2, "ket_noi"))

    assert kind == "filter"
    assert body["must"] == [("library", ("eq", True)), ("grade", ("eq", 2)),
                            ("series", ("any", ("ket_noi", library.SHARED_SERIES)))]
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
