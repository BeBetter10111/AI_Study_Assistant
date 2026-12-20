"""Integration tests over real HTTP (httpx.AsyncClient + ASGITransport), SQLite DB
in memory. These are the edge cases that caused real bugs during
development — kept as regression tests so they do not recur.
"""
import uuid

import pytest

from app.core.quiz_tokens import issue_quiz_id


@pytest.fixture(autouse=True)
def _limits_off(no_rate_limit):
    pass


async def test_health_check(app_client):
    response = await app_client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["checks"]["database"] == "ok"


async def test_register_then_login(app_client):
    email = "frog@example.com"
    password = "hunter22"
    username = "froguser"

    register_response = await app_client.post(
        "/api/auth/register", json={"username": username, "email": email, "password": password}
    )
    assert register_response.status_code == 201
    assert "access_token" in register_response.json()

    dup_response = await app_client.post(
        "/api/auth/register", json={"username": username, "email": email, "password": password}
    )
    assert dup_response.status_code == 409

    bad_login = await app_client.post(
        "/api/auth/login", json={"identifier": email, "password": "wrong"}
    )
    assert bad_login.status_code == 401

    good_login = await app_client.post(
        "/api/auth/login", json={"identifier": email, "password": password}
    )
    assert good_login.status_code == 200
    assert "access_token" in good_login.json()


async def test_upload_requires_auth(app_client):
    response = await app_client.post(
        "/api/documents/upload",
        files={"file": ("a.pdf", b"%PDF-1.4", "application/pdf")},
    )
    assert response.status_code == 401


async def test_upload_rejects_unsupported_extension(app_client):
    register_response = await app_client.post(
        "/api/auth/register",
        json={"username": "extuser", "email": "ext@example.com", "password": "hunter22"},
    )
    token = register_response.json()["access_token"]

    response = await app_client.post(
        "/api/documents/upload",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert response.status_code == 415


@pytest.mark.parametrize("method,path", [
    ("get", f"/api/documents/{uuid.uuid4()}/status"),
    ("post", "/api/chat/query"),
    ("post", "/api/quiz/generate"),
])
async def test_ai_endpoints_require_login(app_client, method, path):
    kwargs = {"json": {"question": "x", "topic": "x"}} if method == "post" else {}
    response = await getattr(app_client, method)(path, **kwargs)
    assert response.status_code == 401


async def test_document_status_rejects_invalid_uuid(app_client, auth_headers):
    response = await app_client.get("/api/documents/not-a-uuid/status", headers=auth_headers)
    assert response.status_code == 400


async def test_document_status_404_for_unknown_document(app_client, auth_headers):
    response = await app_client.get(f"/api/documents/{uuid.uuid4()}/status", headers=auth_headers)
    assert response.status_code == 404


async def test_chat_query_rejects_empty_question(app_client, auth_headers):
    response = await app_client.post("/api/chat/query", json={"question": "   "}, headers=auth_headers)
    assert response.status_code == 400


async def test_chat_query_answers_gracefully_with_no_documents(app_client, auth_headers):
    response = await app_client.post(
        "/api/chat/query", json={"question": "What is in the syllabus?"}, headers=auth_headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["citations"] == []


async def test_quiz_generate_404_without_matching_context(app_client, auth_headers):
    response = await app_client.post(
        "/api/quiz/generate", json={"topic": "OOP", "num_questions": 3}, headers=auth_headers
    )
    assert response.status_code == 404


async def test_quiz_submit_requires_auth(app_client):
    response = await app_client.post(
        f"/api/quiz/{uuid.uuid4()}/submit",
        json={"is_correct": True, "response_time_s": 5, "hints_used": 0},
    )
    assert response.status_code == 401


async def test_quiz_submit_with_auth_updates_difficulty(app_client):
    register_response = await app_client.post(
        "/api/auth/register",
        json={"username": "quizuser", "email": "quiz@example.com", "password": "hunter22"},
    )
    token = register_response.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    profile = await app_client.get("/api/auth/me", headers=headers)
    quiz_id = issue_quiz_id(profile.json()["id"], num_questions=1)

    response = await app_client.post(
        f"/api/quiz/{quiz_id}/submit",
        headers=headers,
        json={"is_correct": True, "response_time_s": 5, "hints_used": 0},
    )
    assert response.status_code == 200
    body = response.json()
    assert "attempt_id" in body
    assert body["next_difficulty"] in {"easy", "medium", "hard"}


async def test_quiz_submit_rejects_negative_response_time(app_client):
    register_response = await app_client.post(
        "/api/auth/register",
        json={"username": "neguser", "email": "neg@example.com", "password": "hunter22"},
    )
    token = register_response.json()["access_token"]

    response = await app_client.post(
        f"/api/quiz/{uuid.uuid4()}/submit",
        headers={"Authorization": f"Bearer {token}"},
        json={"is_correct": True, "response_time_s": -5, "hints_used": 0},
    )
    assert response.status_code == 422
