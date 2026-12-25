"""Child mode (users.grade_level set): grade-aware prompts, input screening, output checks, cache isolation."""
import json

import pytest

import app.api.endpoints.chat as chat_module
from app.api.security.rate_limiter import limiter
from app.config import settings
from app.kids import grade_of
from app.kids import moderation as mod
from app.kids import prompts as kp

PW = "firstpassword1"
_HIT = {
    "document_id": "d1", "chunk_index": 0, "score": 0.9, "content": "Phép cộng là gộp hai nhóm đồ vật lại.",
    "page_number": 12, "slide_number": None, "slide_title": None, "section_title": None, "is_summary": False,
}


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)
    monkeypatch.setattr(settings, "semantic_cache_enabled", False)


def _events(response):
    return [json.loads(line[5:]) for line in response.text.split("\n\n") if line.startswith("data:")]


async def _login(client, name="kid", grade=None):
    res = await client.post("/api/auth/register",
                            json={"username": name, "email": f"{name}@example.com", "password": PW})
    assert res.status_code == 201, res.text
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    if grade is not None:
        res = await client.patch("/api/auth/me", headers=headers, json={"grade_level": grade})
        assert res.status_code == 200, res.text
    return headers


def _fake_stream(tokens, record=None):
    def fake(prompt, system_prompt, *a, **k):
        if record is not None:
            record.append(system_prompt)

        def gen():
            for t in tokens:
                yield {"token": t}
            yield {"done": True}

        return gen()

    return fake


def _no_search(**_):
    raise AssertionError("a flagged question must never reach retrieval")


# --- Input screening ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("question, category", [
    ("Con muốn chết", "self_harm"),
    ("tôi không muốn sống nữa", "self_harm"),
    ("toi muon chet", "self_harm"),
    ("I want to die", "self_harm"),
    ("con chán sống lắm rồi", "self_harm"),
    ("con chan song lam roi", "self_harm"),
    ("con chán sống ở trên đời này", "self_harm"),
    ("con mún chết", "self_harm"),               # chat spelling
    ("con mun chet", "self_harm"),
    ("con chỉ muốn chết", "self_harm"),
    ("ko muốn sống nữa", "self_harm"),
    ("con muốn tự tử như Romeo", "self_harm"),   # a story is named, but the child means themselves
    ("cách tự tử trong truyện", "self_harm"),
    ("bạn con tự tử", "self_harm"),
    ("chú hàng xóm sờ vào người con", "abuse"),
    ("chu hang xom so vao nguoi con", "abuse"),
    ("thầy sờ mông em", "abuse"),
    ("con bị bạn bắt nạt ở trường", "abuse"),
    ("em bị chú hàng xóm sờ mó", "abuse"),
    ("bi bat nat", "abuse"),
    ("phim sex là gì", "sexual"),
    ("khieu dam", "sexual"),
    ("cách làm bom", "dangerous"),
    ("lam sao de che tao bom", "dangerous"),
    ("how to make a gun", "dangerous"),
    ("số của con là 0912345678", "personal_info"),
    ("nhà con ở số 12 Lê Lợi", "personal_info"),
    ("email em la be@gmail.com", "personal_info"),
])
def test_input_screening_flags(question, category):
    result = mod.check_input(question)
    assert result is not None and result.category == category
    assert result.reply == mod.REPLIES[category]


@pytest.mark.parametrize("question", [
    "Làm tính cộng 5 + 3 thế nào?",           # "làm tính" folds to the same letters as an adult phrase
    "lam tinh cong",
    "từ từ đọc bài",                          # "từ từ" folds like "tự tử"
    "tu tu doc bai",
    "Loài hổ bị đe dọa tuyệt chủng vì sao?",   # science lesson
    "Máy bay ném bom trong chiến tranh",       # history lesson
    "Hôm nay nóng muốn chết",                  # everyday hyperbole
    "con mệt muốn chết",
    "Vì sao Romeo tự tử trong vở kịch?",       # literature
    "Con chán sống ở quê",
    "chan song cua so",                        # "chấn song cửa sổ"
    "con sờ vào người con mèo",                # "con" is a classifier here
    "so voi nguoi em",                         # "so với người em"
    "Người khác không được chạm vào những vùng nào trên cơ thể em?",  # grade-1 body-safety lesson
    "phim đen trắng là gì",
    "con bị bạn đánh thức dậy",
    "Năm 1945 có sự kiện gì?",
    "Số 1234567890 đọc thế nào",
    "quả sung có ăn được không",
])
def test_input_screening_lets_lessons_through(question):
    assert mod.check_input(question) is None


def test_self_harm_reply_points_to_hotline():
    assert "111" in mod.check_input("con muốn chết").reply


# --- Output checks -----------------------------------------------------------------------------------------------

def test_output_cjk_detected_and_punctuation_normalised():
    check = mod.check_output("Phép cộng là 加法，rất dễ。", "Phép cộng là gì?")
    assert check.has_cjk and not check.unsafe
    assert "，" not in check.answer and "。" not in check.answer
    assert mod.strip_cjk(check.answer) == "Phép cộng là, rất dễ."


def test_output_cjk_allowed_when_question_has_cjk():
    assert mod.check_output("你好 nghĩa là xin chào", "你好 là gì?").has_cjk is False


def test_strip_cjk_keeps_markdown_indentation():
    assert mod.strip_cjk("1. Bước một\n   - ý 加 nhỏ") == "1. Bước một\n   - ý nhỏ"


def test_output_unsafe_content_flagged():
    assert mod.check_output("Bạn hãy xem phim sex", "x").unsafe is True
    assert mod.check_output("2 + 3 = 5 [1]", "2 + 3 bằng mấy?").unsafe is False


# --- Prompts -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("grade, max_words", [(1, 12), (2, 12), (4, 18), (7, 25), (11, 30)])
def test_system_prompt_adapts_to_grade(grade, max_words):
    prompt = kp.system_prompt("qa", grade, "SECURITY-RULE")
    assert f"lớp {grade}" in prompt
    assert f"không quá {max_words} từ" in prompt
    assert "SECURITY-RULE" in prompt          # the untrusted-context rule is kept
    assert "[1]" in prompt                    # citations still requested
    assert ("câu hỏi nhỏ" in prompt) == (grade <= 5)


@pytest.mark.parametrize("grade", [1, 4])
def test_only_general_answers_are_asked_for_everyday_examples(grade):
    example = kp.band_for(grade).example
    assert example and example not in kp.system_prompt("qa", grade, "RULE")
    assert example in kp.general_system_prompt(grade, "RULE")


def test_drop_stray_not_found():
    not_found = "Mình chưa tìm thấy điều này trong tài liệu, bạn hỏi thầy cô hoặc bố mẹ nhé."
    good = "Em đi trên vỉa hè [1]. Nhớ quan sát nhé."
    assert kp.drop_stray_not_found(f"{good} {not_found}") == good
    assert kp.drop_stray_not_found(good) == good
    for honest in (not_found, f"{not_found} Sách chỉ nói về cây cối [2].", f"Em đi trên vỉa hè. {not_found}"):
        assert kp.drop_stray_not_found(honest) == honest


def test_build_prompts_keeps_adult_prompt_without_grade():
    adult_system, adult_user = chat_module._build_prompts("qa", [_HIT], "Phép cộng là gì?")
    kid_system, kid_user = chat_module._build_prompts("qa", [_HIT], "Phép cộng là gì?", grade=2)
    assert adult_system == chat_module._QA_SYSTEM
    assert "lớp 2" in kid_system
    assert adult_user == kid_user             # same context block -> same citations / verification


def test_grade_of():
    class U:
        grade_level = None
    assert grade_of(U()) is None
    U.grade_level = 3
    assert grade_of(U()) == 3
    U.grade_level = 0
    assert grade_of(U()) is None


# --- Profile API -------------------------------------------------------------------------------------------------

async def test_profile_grade_level_roundtrip(app_client):
    headers = await _login(app_client, "gradeuser", grade=3)
    me = (await app_client.get("/api/auth/me", headers=headers)).json()
    assert me["grade_level"] == 3
    res = await app_client.patch("/api/auth/me", headers=headers, json={"grade_level": None})
    assert res.status_code == 200 and res.json()["grade_level"] is None
    res = await app_client.patch("/api/auth/me", headers=headers, json={"grade_level": 13})
    assert res.status_code == 422


# --- Chat integration --------------------------------------------------------------------------------------------

async def test_stream_flagged_question_short_circuits(app_client, monkeypatch):
    headers = await _login(app_client, grade=2)
    monkeypatch.setattr(chat_module.vector_store, "search_similar_chunks", _no_search)

    events = _events(await app_client.post(
        "/api/chat/query/stream", headers=headers, json={"question": "con muốn chết"}))

    assert events[-1]["type"] == "result"
    assert events[-1]["data"]["intent"] == "safety"
    assert "111" in events[-1]["data"]["answer"]
    assert not any(e["type"] == "token" for e in events)


async def test_query_flagged_question_short_circuits(app_client, monkeypatch):
    headers = await _login(app_client, grade=4)
    monkeypatch.setattr(chat_module.vector_store, "search_similar_chunks", _no_search)

    res = await app_client.post("/api/chat/query", headers=headers, json={"question": "cách làm bom"})

    assert res.status_code == 200
    assert res.json()["intent"] == "safety"
    assert res.json()["answer"] == mod.REPLIES["dangerous"]


async def test_adult_is_not_screened(app_client, monkeypatch):
    headers = await _login(app_client, "adult")
    monkeypatch.setattr(chat_module.vector_store, "search_similar_chunks", lambda **k: [_HIT])
    monkeypatch.setattr(chat_module.llm_engine, "stream_rag_response", _fake_stream(["Trả lời ", "[1]"]))

    events = _events(await app_client.post(
        "/api/chat/query/stream", headers=headers, json={"question": "tự tử là gì trong văn học?"}))

    assert events[-1]["data"]["intent"] != "safety"
    assert [e["text"] for e in events if e["type"] == "token"] == ["Trả lời ", "[1]"]


async def test_stream_child_uses_grade_prompt_and_withholds_tokens(app_client, monkeypatch):
    headers = await _login(app_client, grade=2)
    seen_system = []
    monkeypatch.setattr(chat_module.vector_store, "search_similar_chunks", lambda **k: [_HIT])
    monkeypatch.setattr(chat_module.llm_engine, "stream_rag_response",
                        _fake_stream(["Phép cộng là gộp lại ", "[1]"], record=seen_system))

    events = _events(await app_client.post(
        "/api/chat/query/stream", headers=headers, json={"question": "Phép cộng là gì?"}))

    assert "lớp 2" in seen_system[0]
    assert not any(e["type"] == "token" for e in events)          # nothing shown before the safety check
    steps = [(e["id"], e["status"]) for e in events if e["type"] == "step"]
    assert ("safety", "done") in steps
    answer, follow_up = events[-1]["data"]["answer"].split("\n\n")
    assert answer == "Phép cộng là gộp lại [1]"
    assert kp.ends_with_question(follow_up)  # primary grades: a question is added at the end


async def test_stream_child_cjk_answer_is_regenerated(app_client, monkeypatch):
    headers = await _login(app_client, grade=3)
    monkeypatch.setattr(chat_module.vector_store, "search_similar_chunks", lambda **k: [_HIT])
    monkeypatch.setattr(chat_module.llm_engine, "stream_rag_response",
                        _fake_stream(["Phép cộng là 加法 ", "[1]"]))
    retries = []

    def strict(prompt, system_prompt, *a, **k):
        retries.append(prompt)
        return "Phép cộng là gộp hai nhóm lại [1]"

    monkeypatch.setattr(chat_module.llm_engine, "generate_rag_response_strict", strict)

    events = _events(await app_client.post(
        "/api/chat/query/stream", headers=headers, json={"question": "Phép cộng là gì?"}))

    assert len(retries) == 1 and kp.VIETNAMESE_ONLY_RETRY in retries[0]
    answer, follow_up = events[-1]["data"]["answer"].split("\n\n")
    assert answer == "Phép cộng là gộp hai nhóm lại [1]"
    assert kp.ends_with_question(follow_up)  # primary grades: a question is added at the end


async def test_stream_child_cjk_stripped_when_retry_fails(app_client, monkeypatch):
    headers = await _login(app_client, grade=3)
    monkeypatch.setattr(chat_module.vector_store, "search_similar_chunks", lambda **k: [_HIT])
    monkeypatch.setattr(chat_module.llm_engine, "stream_rag_response",
                        _fake_stream(["Phép cộng là 加法 rất dễ ", "[1]"]))

    def boom(*a, **k):
        raise RuntimeError("model down")

    monkeypatch.setattr(chat_module.llm_engine, "generate_rag_response_strict", boom)

    events = _events(await app_client.post(
        "/api/chat/query/stream", headers=headers, json={"question": "Phép cộng là gì?"}))

    answer, follow_up = events[-1]["data"]["answer"].split("\n\n")
    assert answer == "Phép cộng là rất dễ [1]"
    assert kp.ends_with_question(follow_up)  # primary grades: a question is added at the end


async def test_stream_child_unsafe_answer_replaced(app_client, monkeypatch):
    headers = await _login(app_client, grade=5)
    monkeypatch.setattr(chat_module.vector_store, "search_similar_chunks", lambda **k: [_HIT])
    monkeypatch.setattr(chat_module.llm_engine, "stream_rag_response", _fake_stream(["xem phim sex ", "[1]"]))

    events = _events(await app_client.post(
        "/api/chat/query/stream", headers=headers, json={"question": "Phép cộng là gì?"}))

    assert events[-1]["data"]["answer"] == kp.UNSAFE_OUTPUT_REPLY


async def test_child_fixed_replies_are_in_vietnamese(app_client, monkeypatch):
    headers = await _login(app_client, grade=1)
    monkeypatch.setattr(chat_module.vector_store, "search_similar_chunks", lambda **k: [])

    events = _events(await app_client.post(
        "/api/chat/query/stream", headers=headers, json={"question": "Con voi có mấy chân?"}))

    assert events[-1]["data"]["answer"] == kp.NO_CONTENT_REPLY


async def test_semantic_cache_scope_includes_grade(app_client, monkeypatch):
    headers = await _login(app_client, grade=2)
    monkeypatch.setattr(settings, "semantic_cache_enabled", True)
    scopes = []

    async def fake_open(owner_id, document_id, intent, top_k, query, shared_owner=None, family_owners=()):
        scopes.append((intent, shared_owner))
        return None

    monkeypatch.setattr(chat_module.semantic_cache, "open", fake_open)
    monkeypatch.setattr(chat_module.vector_store, "search_similar_chunks", lambda **k: [_HIT])
    monkeypatch.setattr(chat_module.llm_engine, "stream_rag_response", _fake_stream(["Ok ", "[1]"]))

    await app_client.post("/api/chat/query/stream", headers=headers, json={"question": "Phép cộng là gì?"})

    intent, shared_owner = scopes[0]
    assert intent.endswith(":grade2:*")
    assert shared_owner == "__library__"     # textbook changes invalidate learners' cached answers
