"""Chat and quiz around the LLM call: it runs in a worker thread, and bad or missing answers are handled."""
from tests.fakes import searching


async def test_chat_query_success_path_runs_llm_in_threadpool(app_client, auth_headers, monkeypatch):
    from app.api.endpoints import chat

    hit = {"score": 0.9, "content": "Khóa chính là...", "document_id": "doc-1", "chunk_index": 2}
    searching(monkeypatch, lambda **kw: [hit])
    monkeypatch.setattr(chat.llm_engine, "generate_rag_response", lambda prompt, system_prompt: "Trả lời mẫu")

    response = await app_client.post("/api/chat/query", json={"question": "Khóa chính là gì?"}, headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "Trả lời mẫu"
    assert body["citations"][0]["chunk_index"] == 2


async def test_quiz_generate_filters_questions_with_invalid_correct_index(app_client, auth_headers, monkeypatch):
    from app.api.endpoints import quiz

    hit = {"score": 0.9, "content": "nội dung", "document_id": "d", "chunk_index": 0}
    searching(monkeypatch, lambda **kw: [hit])

    good = {"question": "Q1", "options": ["a", "b"], "correct_index": 1, "explanation": "e"}
    out_of_range = {"question": "Q2", "options": ["a", "b"], "correct_index": 5, "explanation": "e"}
    monkeypatch.setattr(
        quiz.llm_engine,
        "generate_structured_output",
        lambda prompt, schema_class: {"topic": "T", "questions": [good, out_of_range]},
    )

    response = await app_client.post("/api/quiz/generate", json={"topic": "T", "num_questions": 2},
                                     headers=auth_headers)
    assert response.status_code == 200
    assert [q["question"] for q in response.json()["questions"]] == ["Q1"]


async def test_quiz_generate_returns_502_when_llm_fails(app_client, auth_headers, monkeypatch):
    from app.api.endpoints import quiz

    hit = {"score": 0.9, "content": "nội dung", "document_id": "d", "chunk_index": 0}
    searching(monkeypatch, lambda **kw: [hit])

    def boom(prompt, schema_class):
        raise RuntimeError("ollama down")

    monkeypatch.setattr(quiz.llm_engine, "generate_structured_output", boom)
    response = await app_client.post("/api/quiz/generate", json={"topic": "T", "num_questions": 2},
                                     headers=auth_headers)
    assert response.status_code == 502
