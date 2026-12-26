import httpx
import pytest
from pydantic import BaseModel

from asa_common import llm_engine as llm_module
from asa_common.config import settings
from asa_common.llm_engine import LLMEngineManager


class _Schema(BaseModel):
    topic: str
    count: int


def _ollama_engine(monkeypatch) -> LLMEngineManager:
    monkeypatch.setattr(settings, "llm_backend", "ollama")
    monkeypatch.setattr(settings, "ollama_base_url", "http://ollama.test:11434/")
    monkeypatch.setattr(settings, "ollama_model_name", "qwen2.5:3b")
    return LLMEngineManager()


def _fake_post(monkeypatch, handler):
    def post(url, json=None, headers=None, timeout=None):
        request = httpx.Request("POST", url)
        return handler(url, json, timeout, request)

    monkeypatch.setattr(llm_module.httpx, "post", post)


def test_invalid_backend_fails_fast(monkeypatch):
    monkeypatch.setattr(settings, "llm_backend", "olama")
    with pytest.raises(ValueError):
        LLMEngineManager()


def test_ollama_backend_is_selected(monkeypatch):
    engine = _ollama_engine(monkeypatch)
    assert engine.backend == "ollama"


def test_ollama_rag_response_sends_expected_payload(monkeypatch):
    engine = _ollama_engine(monkeypatch)
    captured = {}

    def handler(url, payload, timeout, request):
        captured.update(url=url, payload=payload, timeout=timeout)
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "  Xin chào  "}}, request=request)

    _fake_post(monkeypatch, handler)
    answer = engine.generate_rag_response(prompt="Câu hỏi?", system_prompt="Hệ thống", max_tokens=123)

    assert answer == "Xin chào"
    assert captured["url"] == "http://ollama.test:11434/api/chat"
    payload = captured["payload"]
    assert payload["model"] == "qwen2.5:3b"
    assert payload["stream"] is False
    assert [m["role"] for m in payload["messages"]] == ["system", "user"]
    assert payload["options"]["num_predict"] == 123
    assert payload["options"]["num_ctx"] == settings.ollama_num_ctx
    assert "format" not in payload
    assert captured["timeout"] == settings.ollama_timeout_s


def test_ollama_unreachable_returns_friendly_message(monkeypatch):
    engine = _ollama_engine(monkeypatch)

    def handler(url, payload, timeout, request):
        raise httpx.ConnectError("refused", request=request)

    _fake_post(monkeypatch, handler)
    answer = engine.generate_rag_response(prompt="q", system_prompt="s")
    assert "Ollama" in answer and "http://ollama.test:11434" in answer


def test_ollama_timeout_returns_friendly_message(monkeypatch):
    engine = _ollama_engine(monkeypatch)

    def handler(url, payload, timeout, request):
        raise httpx.ReadTimeout("slow", request=request)

    _fake_post(monkeypatch, handler)
    assert "too slowly" in engine.generate_rag_response(prompt="q", system_prompt="s")


def test_ollama_missing_model_tells_user_to_pull(monkeypatch):
    engine = _ollama_engine(monkeypatch)

    def handler(url, payload, timeout, request):
        return httpx.Response(404, json={"error": "model not found"}, request=request)

    _fake_post(monkeypatch, handler)
    assert "ollama pull qwen2.5:3b" in engine.generate_rag_response(prompt="q", system_prompt="s")


def test_ollama_structured_output_valid_json(monkeypatch):
    engine = _ollama_engine(monkeypatch)
    captured = {}

    def handler(url, payload, timeout, request):
        captured.update(payload=payload)
        return httpx.Response(
            200, json={"message": {"content": '{"topic": "OOP", "count": 3}'}}, request=request
        )

    _fake_post(monkeypatch, handler)
    result = engine.generate_structured_output(prompt="Tạo quiz", schema_class=_Schema)

    assert result == {"topic": "OOP", "count": 3}
    assert captured["payload"]["format"] == _Schema.model_json_schema()
    assert "Tạo quiz" in captured["payload"]["messages"][0]["content"]


@pytest.mark.parametrize("bad_content", ["không phải json", '{"topic": "OOP"}', '{"topic": "OOP", "count": "abc"}'])
def test_ollama_structured_output_rejects_bad_json(monkeypatch, bad_content):
    engine = _ollama_engine(monkeypatch)

    def handler(url, payload, timeout, request):
        return httpx.Response(200, json={"message": {"content": bad_content}}, request=request)

    _fake_post(monkeypatch, handler)
    with pytest.raises(ValueError):
        engine.generate_structured_output(prompt="x", schema_class=_Schema)


def test_ollama_structured_output_unreachable_raises_runtime_error(monkeypatch):
    engine = _ollama_engine(monkeypatch)

    def handler(url, payload, timeout, request):
        raise httpx.ConnectError("refused", request=request)

    _fake_post(monkeypatch, handler)
    with pytest.raises(RuntimeError):
        engine.generate_structured_output(prompt="x", schema_class=_Schema)


def _vllm_engine(monkeypatch) -> LLMEngineManager:
    monkeypatch.setattr(settings, "llm_backend", "vllm")
    monkeypatch.setattr(settings, "vllm_base_url", "http://vllm.test:8000/v1/")
    monkeypatch.setattr(settings, "llm_model_name", "Qwen/test")
    return LLMEngineManager()


def test_vllm_text_and_structured_output_use_the_openai_api(monkeypatch):
    engine = _vllm_engine(monkeypatch)
    seen = []

    def handler(url, payload, timeout, request):
        seen.append((url, payload))
        content = '{"topic": "OOP", "count": 1}' if "response_format" in payload else " vllm trả lời "
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]}, request=request)

    _fake_post(monkeypatch, handler)
    assert engine.generate_rag_response(prompt="q", system_prompt="s", max_tokens=9) == "vllm trả lời"
    assert engine.generate_structured_output(prompt="p", schema_class=_Schema) == {"topic": "OOP", "count": 1}
    assert seen[0][0] == "http://vllm.test:8000/v1/chat/completions"
    assert seen[0][1]["model"] == "Qwen/test" and seen[0][1]["max_tokens"] == 9
    assert seen[1][1]["response_format"]["json_schema"]["schema"] == _Schema.model_json_schema()


def test_vllm_unreachable_is_reported(monkeypatch):
    engine = _vllm_engine(monkeypatch)

    def handler(url, payload, timeout, request):
        raise httpx.ConnectError("refused", request=request)

    _fake_post(monkeypatch, handler)
    assert "vLLM" in engine.generate_rag_response(prompt="q", system_prompt="s")
    with pytest.raises(RuntimeError):
        engine.generate_structured_output(prompt="p", schema_class=_Schema)


@pytest.mark.parametrize("make,body", [
    (_vllm_engine, 'data: {"choices":[{"delta":{"role":"assistant"}}]}\n\n'
                   'data: {"choices":[{"delta":{"content":"Xin "}}]}\n\n'
                   'data: {"choices":[{"delta":{"content":"chào"}}]}\n\ndata: [DONE]\n\n'),
    (_ollama_engine, '{"message":{"content":"Xin "}}\n{"message":{"content":"chào"}}\n{"done":true}\n'),
])
def test_streaming_gives_the_same_events_for_both_backends(monkeypatch, make, body):
    engine = make(monkeypatch)
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text=body))

    def stream(method, url, **kwargs):
        return httpx.Client(transport=transport).stream(method, url, **kwargs)

    monkeypatch.setattr(llm_module.httpx, "stream", stream)
    events = list(engine.stream_rag_response("q", "s"))
    assert [e["token"] for e in events[:-1]] == ["Xin ", "chào"] and events[-1]["done"] is True
