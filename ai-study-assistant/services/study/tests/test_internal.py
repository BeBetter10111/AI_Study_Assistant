"""What the other services use of this one: the private API and the user.deleted event."""
import uuid

import httpx
import pytest
from asa_common.events import USER_DELETED
from asa_common.internal import identity
from sqlalchemy import select

import app.core.database as coredb
from app.document_index import client
from app.models import (
    ChatMessage,
    Conversation,
    Document,
    DocumentIndexOutbox,
    Exam,
    ExamAttempt,
    ExamQuestion,
    QuestionBankItem,
    QuizAttempt,
)

STUDY = {"Authorization": "Bearer test-study-token"}


async def _document(owner, name="a.pdf", **fields):
    async with coredb.async_session() as s:
        doc = Document(owner_id=owner, filename=name, status="embedded", index_revision=1, **fields)
        s.add(doc)
        await s.commit()
        return doc.id


async def test_material_search_covers_own_documents_only(app_client, accounts, monkeypatch):
    parent = accounts.add("mom")
    child = accounts.add("an", parent_id=parent.id)
    mine = await _document(child.id, "vở của em.pdf")
    await _document(parent.id, "của mẹ.pdf")

    async def call(path, request):
        return {"hits": [{"document_id": str(ref.document_id), "index_revision": 1, "content": "c"}
                         for ref in request.documents]}

    monkeypatch.setattr(client, "_call", call)
    body = {"user_id": str(child.id), "query": "vòng lặp", "limit": 5}
    assert (await app_client.post("/internal/v1/materials/search", json=body)).status_code == 403
    hits = (await app_client.post("/internal/v1/materials/search", json=body, headers=STUDY)).json()["hits"]
    assert [(h["document_id"], h["filename"]) for h in hits] == [(str(mine), "vở của em.pdf")]

    current = await app_client.post("/internal/v1/materials/current", headers=STUDY, json={
        "user_id": str(child.id), "sources": {str(mine): 1, str(uuid.uuid4()): 1}})
    assert current.json() == {"sources": {str(mine): 1}}


async def test_deleted_account_leaves_nothing_but_the_schools_textbooks(app_client, accounts):
    gone, stays = accounts.add("gone", role="Admin"), accounts.add("stays")
    personal = await _document(gone.id, storage_path="a.pdf")
    book = await _document(gone.id, "sgk.pdf", is_library=True, grade_level=1, subject="toan")
    async with coredb.async_session() as s:
        for uid in (gone.id, stays.id):
            conversation, exam = Conversation(owner_id=uid, title="t"), Exam(owner_id=uid, title="e")
            s.add_all([conversation, exam, QuizAttempt(user_id=uid, is_correct=True, response_time_s=1.0)])
            await s.flush()
            s.add(ChatMessage(conversation_id=conversation.id, role="user", content="q"))
        await s.commit()

    for _ in range(2):      # delivered twice: the second time changes nothing
        await accounts.on_event(USER_DELETED, {"user_id": str(gone.id)})

    async with coredb.async_session() as s:
        async def rows(model):
            return (await s.scalars(select(model))).all()
        assert [(d.id, d.owner_id) for d in await rows(Document)] == [(book, None)]
        assert {c.owner_id for c in await rows(Conversation)} == {stays.id} == {e.owner_id for e in await rows(Exam)}
        assert len(await rows(ChatMessage)) == 1 and len(await rows(QuizAttempt)) == 1
        assert await rows(ExamQuestion) == await rows(ExamAttempt) == await rows(QuestionBankItem) == []
        removal, = await rows(DocumentIndexOutbox)
        assert removal.document_id == personal and removal.command["kind"] == "delete" and removal.remove_original


@pytest.mark.parametrize("path", ["/api/documents", "/api/conversations"])
async def test_identity_outage_is_503_not_a_sign_out(app_client, auth_headers, path):
    def down(request):
        raise httpx.ConnectError("down")

    identity.transport = httpx.MockTransport(down)
    assert (await app_client.get(path, headers=auth_headers)).status_code == 503
