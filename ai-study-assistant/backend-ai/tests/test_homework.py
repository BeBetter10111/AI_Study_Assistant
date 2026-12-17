"""Step 4 of child mode: kid-friendly quiz reward/RL policy and the homework coach (hints instead of answers)."""
import json
import random
from fractions import Fraction
from types import SimpleNamespace as Msg

import pytest

import app.api.endpoints.chat as chat_module
from app.agent.tools.math_tool import MathResult
from app.api.security.rate_limiter import limiter
from app.config import settings
from app.kids import homework as hw
from app.rl import agent
from app.rl.reward import compute_kid_reward

PW = "firstpassword1"


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)
    monkeypatch.setattr(settings, "semantic_cache_enabled", False)


@pytest.fixture
def calculator(monkeypatch):
    """Deterministic stand-in for the SymPy sandbox (a subprocess; slow to start on CI machines)."""
    def evaluate(expression, timeout_s=None):
        try:
            value = eval(expression, {"__builtins__": {}})  # test-only: expressions come from the cases below
        except Exception as exc:  # noqa: BLE001
            return MathResult(ok=False, expression=expression, error=str(exc))
        return MathResult(ok=True, expression=expression, result=str(Fraction(value).limit_denominator()))

    monkeypatch.setattr(hw.math_tool, "evaluate", evaluate)


# --- RL ----------------------------------------------------------------------------------------------------------

def test_kid_reward_ignores_speed_and_counts_hints():
    assert compute_kid_reward(True, 0) == 1.0
    assert compute_kid_reward(True, 1) == pytest.approx(0.8)
    assert compute_kid_reward(True, 9) == pytest.approx(0.4)      # capped at 3 hints
    assert compute_kid_reward(False, 0) == 0.0


# The threshold rule, kept for callers that still use it (update_state now uses app/rl/bandit.py).
@pytest.mark.parametrize("history, answers_at_level, start, expected", [
    ([1.0], 1, 0, 0),                 # one lucky answer is not enough
    ([1.0, 1.0], 2, 0, 0),
    ([1.0, 1.0, 1.0], 3, 0, 1),       # three good answers at this level -> up
    ([1.0, 1.0, 0.0], 3, 0, 0),       # mean 0.67 -> stay
    ([0.0, 0.0, 0.0], 3, 1, 0),       # three wrong -> down
    ([1.0, 0.0, 0.0], 3, 1, 0),       # mean 0.33 -> down
    ([0.0, 0.0, 0.0], 2, 1, 1),       # not enough answers since the last change
])
def test_next_index_kid(history, answers_at_level, start, expected):
    assert agent.next_index_kid(start, history, answers_at_level) == expected


@pytest.fixture
def memory_store(monkeypatch):
    states = {}

    async def load(user_id, db):
        return dict(states.get(user_id, {"difficulty_index": 0, "reward_history": [], "answers_at_level": 0}))

    async def save(user_id, state, db):
        states[user_id] = dict(state)

    monkeypatch.setattr(agent, "load_state", load)
    monkeypatch.setattr(agent, "save_state", save)
    return states


async def test_slow_correct_kid_still_moves_up(memory_store):
    # Speed is ignored for school learners: slow right answers still raise the level, one step at a time.
    slow_correct = {"is_correct": True, "response_time_s": 120, "hints_used": 0}
    order = {"easy": 0, "medium": 1, "hard": 2}
    finals = []
    for seed in range(30):
        rng = random.Random(seed)
        levels = ["easy"] + [await agent.update_state(f"kid-{seed}", slow_correct, db=None, grade=1, rng=rng)
                             for _ in range(10)]
        assert all(abs(order[a] - order[b]) <= 1 for a, b in zip(levels, levels[1:]))   # never easy -> hard
        finals.append(levels[-1])
    assert finals.count("easy") <= 3


async def test_adult_reward_counts_speed(memory_store):
    slow_correct = {"is_correct": True, "response_time_s": 120, "hints_used": 0}
    fast_correct = {"is_correct": True, "response_time_s": 1, "hints_used": 0}
    for _ in range(3):
        await agent.update_state("adult-slow", slow_correct, db=None, rng=random.Random(0))
        await agent.update_state("adult-fast", fast_correct, db=None, rng=random.Random(0))
    assert memory_store["adult-fast"]["ability"][0] > memory_store["adult-slow"]["ability"][0]


async def test_kid_negative_time_rejected(memory_store):
    with pytest.raises(ValueError):
        await agent.update_state("kid", {"is_correct": True, "response_time_s": -1}, db=None, grade=2)


# --- Detection & planning ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("question, kind", [
    ("15 - 7 bằng mấy?", "math"),
    ("Lan có 15 cái kẹo, cho Hoa 7 cái. Lan còn mấy cái?", "math"),
    ("tìm x biết x + 3 = 7", "math"),
    ("Viết đoạn văn tả con mèo", "writing"),
    ("giải giúp con bài này", "exercise"),
    ("Số 27 gồm mấy chục và mấy đơn vị?", "math"),
    ("63 có bao nhiêu chục?", "math"),
    ("Trái Đất có bao nhiêu châu lục?", None),      # a fact question, answered from the textbook
    ("Phép cộng là gì?", None),
    ("Năm 1945 có sự kiện gì?", None),
])
def test_kind_of(question, kind):
    assert hw.kind_of(question) == kind


_CHAIN = [Msg(role="user", content="15 - 7 bằng mấy?"), Msg(role="assistant", content="💡 Gợi ý 1/3:\nĐề cho gì?")]


@pytest.mark.parametrize("question, level, attempt", [
    ("con chưa hiểu", 2, None),
    ("Gợi ý tiếp", 2, None),
    ("8", 1, "8"),
    ("15 - 7 = 9", 1, "15 - 7 = 9"),
    ("là 8 cái ạ", 1, "là 8 cái ạ"),
])
def test_plan_turn_continues_chain(question, level, attempt):
    turn = hw.plan_turn(question, _CHAIN)
    assert turn.problem == "15 - 7 bằng mấy?"
    assert (turn.level, turn.attempt) == (level, attempt)


def test_plan_turn_new_question_breaks_chain():
    assert hw.plan_turn("Phép trừ là gì?", _CHAIN) is None
    assert hw.plan_turn("Con mèo có mấy chân?", _CHAIN) is None


def test_plan_turn_reaches_solution_then_stops():
    history = _CHAIN + [Msg(role="user", content="gợi ý"), Msg(role="assistant", content="💡 Gợi ý 2/3:\n..."),
                        Msg(role="user", content="gợi ý"), Msg(role="assistant", content="💡 Gợi ý 3/3:\n...")]
    turn = hw.plan_turn("gợi ý tiếp", history)
    assert turn.level == 4 and turn.is_solution
    after = history + [Msg(role="user", content="gợi ý tiếp"), Msg(role="assistant", content="✅ Lời giải:\n...")]
    assert hw.plan_turn("con chưa hiểu", after) is None             # the chain is over


def test_plan_turn_survives_truncated_history():
    truncated = [Msg(role="user", content="45 + 27 = ?"), Msg(role="assistant", content="💡 Gợi ý 2/3:\n..."),
                 Msg(role="user", content="gợi ý"), Msg(role="assistant", content="💡 Gợi ý 3/3:\n...")]
    assert hw.plan_turn("gợi ý tiếp", truncated).problem == "45 + 27 = ?"


def test_plan_turn_accepts_dict_history():
    history = [{"role": "user", "content": "15 - 7 bằng mấy?"}, {"role": "assistant", "content": "💡 Gợi ý 1/3:\n?"}]
    assert hw.plan_turn("8", history).attempt == "8"


# --- Deterministic answers ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("problem, answer", [
    ("15 - 7 bằng mấy?", {8}),
    ("Bài 3: 45 + 27 = ?", {72}),          # "3:" is a label, not a division
    ("Câu 2. 8 - 5 = ?", {3}),
    ("12 : 3 = ?", {4}),                   # ":" is division in Vietnamese primary school
    ("3 × 4", {12}),
    ("(2 + 3) x 4 = ?", {20}),
    ("Tính 2,5 + 1,5", {4}),               # decimal comma
    ("3/4 + 1/2", {Fraction(5, 4)}),
])
def test_expected_answer(calculator, problem, answer):
    assert set(hw.expected_answer(problem).values) == answer


@pytest.mark.parametrize("problem", [
    "Lan có 15 cái kẹo, cho Hoa 7 cái. Lan còn mấy cái?",   # word problem: left to the LLM
    "Tính: 3 + 4; 5 + 6",                                     # several calculations: ambiguous
    "3 + 4, 5 + 6",
])
def test_expected_answer_unknown(calculator, problem):
    assert hw.expected_answer(problem) is None


def test_attempt_check_and_leak_guard(calculator):
    expected = hw.expected_answer("15 - 7 bằng mấy?")
    assert hw.is_correct("15 - 7 = 8", expected) and hw.is_correct("là 8 cái", expected)
    assert not hw.is_correct("9", expected)
    assert hw.leaks_answer("Kết quả là 8 nhé", "15 - 7 bằng mấy?", expected)
    assert not hw.leaks_answer("Bạn thử tính 15 - 7 = ? nhé", "15 - 7 bằng mấy?", expected)
    assert not hw.leaks_answer("anything 8", "x", None)


def test_split_judgement():
    assert hw.split_judgement("ĐÚNG\nGiỏi lắm") == ("correct", "Giỏi lắm")
    assert hw.split_judgement("CHƯA ĐÚNG\nThử lại") == ("wrong", "Thử lại")
    assert hw.split_judgement("**ĐÚNG**: giỏi") == ("correct", "giỏi")
    assert hw.split_judgement("Không có nhãn") == (None, "Không có nhãn")


# --- Chat integration ----------------------------------------------------------------------------------------------

def _events(response):
    return [json.loads(line[5:]) for line in response.text.split("\n\n") if line.startswith("data:")]


async def _login(client, name="kid", grade=2):
    res = await client.post("/api/auth/register",
                            json={"username": name, "email": f"{name}@example.com", "password": PW})
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    if grade is not None:
        await client.patch("/api/auth/me", headers=headers, json={"grade_level": grade})
    return headers


@pytest.fixture
def llm(monkeypatch):
    """Records the hint prompts; returns the queued replies (default: a harmless hint).

    These tests exercise the LLM path, so the instant code-written hints for simple sums are switched off here.
    """
    monkeypatch.setattr(settings, "kid_instant_math_hints", False)
    monkeypatch.setattr(settings, "kid_instant_first_hint", False)
    state = {"calls": [], "replies": []}

    def strict(prompt, system_prompt, *a, **k):
        state["calls"].append((system_prompt, prompt))
        return state["replies"].pop(0) if state["replies"] else "Đề bài cho biết gì, và hỏi gì nhỉ?"

    monkeypatch.setattr(chat_module.llm_engine, "generate_rag_response_strict", strict)
    monkeypatch.setattr(chat_module.vector_store, "search_similar_chunks", lambda **k: [])
    return state


async def _ask(client, headers, question, history=()):
    res = await client.post("/api/chat/query/stream", headers=headers,
                            json={"question": question, "history": list(history)})
    return _events(res)[-1]["data"]


async def test_kid_exercise_gets_first_hint_not_answer(app_client, calculator, llm):
    headers = await _login(app_client)
    data = await _ask(app_client, headers, "15 - 7 bằng mấy?")
    assert data["intent"] == "homework_hint"
    assert data["answer"].startswith("💡 Gợi ý 1/3:")
    system, _ = llm["calls"][0]
    assert "lớp 2" in system and "không làm hộ" in system


async def test_hint_that_leaks_answer_is_replaced(app_client, calculator, llm):
    headers = await _login(app_client)
    llm["replies"] = ["Đáp án là 8 đó!"]
    data = await _ask(app_client, headers, "15 - 7 bằng mấy?")
    assert "8" not in data["answer"].split(":", 1)[1]
    assert data["answer"].endswith(hw.FALLBACK_HINTS[1])


async def test_correct_attempt_checked_by_calculator(app_client, calculator, llm):
    headers = await _login(app_client)
    history = [{"role": "user", "content": "15 - 7 bằng mấy?"},
               {"role": "assistant", "content": "💡 Gợi ý 1/3:\nĐề cho gì?"}]
    data = await _ask(app_client, headers, "là 8 ạ", history)
    assert data["intent"] == "homework_correct" and "Đúng rồi" in data["answer"]
    assert llm["calls"] == []                       # no LLM involved in grading arithmetic


async def test_wrong_attempt_gets_next_hint(app_client, calculator, llm):
    headers = await _login(app_client)
    history = [{"role": "user", "content": "15 - 7 bằng mấy?"},
               {"role": "assistant", "content": "💡 Gợi ý 1/3:\nĐề cho gì?"}]
    data = await _ask(app_client, headers, "9", history)
    assert data["intent"] == "homework_hint"
    assert data["answer"].startswith("💡 Gợi ý 2/3:") and hw.WRONG_PREFIX in data["answer"]


async def test_solution_after_three_hints_uses_checked_answer(app_client, calculator, llm):
    headers = await _login(app_client)
    history = [{"role": "user", "content": "15 - 7 bằng mấy?"},
               {"role": "assistant", "content": "💡 Gợi ý 3/3:\n15 - 7 = ?"}]
    data = await _ask(app_client, headers, "gợi ý tiếp", history)
    assert data["intent"] == "homework_solution" and data["answer"].startswith("✅ Lời giải:")
    _, prompt = llm["calls"][0]
    assert "15 - 7 = 8" in prompt                   # the LLM explains the calculator's answer


async def test_word_problem_attempt_judged_by_label(app_client, calculator, llm):
    headers = await _login(app_client)
    history = [{"role": "user", "content": "Lan có 15 cái kẹo, cho Hoa 7 cái. Lan còn mấy cái?"},
               {"role": "assistant", "content": "💡 Gợi ý 1/3:\nĐề cho gì?"}]
    llm["replies"] = ["ĐÚNG\nLan còn 8 cái kẹo vì 15 - 7 = 8."]
    data = await _ask(app_client, headers, "8 cái", history)
    assert data["intent"] == "homework_correct" and "Lan còn 8" in data["answer"]


async def test_adult_gets_direct_answer(app_client, calculator, llm):
    headers = await _login(app_client, "adult", grade=None)
    data = await _ask(app_client, headers, "15 - 7 bằng mấy?")
    assert not data["intent"].startswith("homework")


async def test_coach_can_be_disabled(app_client, calculator, llm, monkeypatch):
    monkeypatch.setattr(settings, "kid_homework_enabled", False)
    headers = await _login(app_client)
    data = await _ask(app_client, headers, "15 - 7 bằng mấy?")
    assert not data["intent"].startswith("homework")


async def test_non_stream_query_also_coaches(app_client, calculator, llm):
    headers = await _login(app_client)
    res = await app_client.post("/api/chat/query", headers=headers, json={"question": "45 + 27 = ?"})
    assert res.json()["intent"] == "homework_hint"


# --- Speed on a slow (CPU) model: fewer calls, shorter prompts, capped output -------------------------------------
@pytest.fixture
def counted(monkeypatch):
    """Counts textbook searches and records the keyword arguments of every LLM call (LLM path: no instant hints)."""
    monkeypatch.setattr(settings, "kid_instant_math_hints", False)
    monkeypatch.setattr(settings, "kid_instant_first_hint", False)
    state = {"searches": 0, "kwargs": [], "replies": []}

    def search(**k):
        state["searches"] += 1
        return []

    def strict(prompt, system_prompt, *a, **k):
        state["kwargs"].append(k)
        return state["replies"].pop(0) if state["replies"] else "Đề bài cho biết gì, và hỏi gì nhỉ?"

    monkeypatch.setattr(chat_module.vector_store, "search_similar_chunks", search)
    monkeypatch.setattr(chat_module.llm_engine, "generate_rag_response_strict", strict)
    return state


async def test_math_hint_and_answer_check_skip_textbook_search(app_client, calculator, counted):
    headers = await _login(app_client)
    await _ask(app_client, headers, "15 - 7 bằng mấy?")
    history = [{"role": "user", "content": "Lan có 15 cái kẹo, cho Hoa 7 cái. Lan còn mấy cái?"},
               {"role": "assistant", "content": "💡 Gợi ý 1/3:\nĐề cho gì?"}]
    counted["replies"] = ["CHƯA ĐÚNG\nBạn đếm lại nhé."]
    await _ask(app_client, headers, "6", history)
    assert counted["searches"] == 0


async def test_writing_hint_still_uses_textbook(app_client, calculator, counted):
    headers = await _login(app_client, grade=3)
    await _ask(app_client, headers, "Viết giúp con đoạn văn tả con mèo nhà em")
    assert counted["searches"] >= 1


async def test_homework_llm_output_is_capped(app_client, calculator, counted, monkeypatch):
    monkeypatch.setattr(settings, "kid_hint_max_tokens", 123)
    monkeypatch.setattr(settings, "kid_solution_max_tokens", 321)
    headers = await _login(app_client)
    await _ask(app_client, headers, "15 - 7 bằng mấy?")
    history = [{"role": "user", "content": "15 - 7 bằng mấy?"},
               {"role": "assistant", "content": "💡 Gợi ý 3/3:\n15 - 7 = ?"}]
    await _ask(app_client, headers, "gợi ý tiếp", history)
    assert [k.get("max_tokens") for k in counted["kwargs"]] == [123, 321]


async def test_homework_cjk_is_stripped_without_second_llm_call(app_client, calculator, counted):
    headers = await _login(app_client)
    counted["replies"] = ["Bạn thử 加法 đếm từng cái kẹo nhé?"]
    data = await _ask(app_client, headers, "15 - 7 bằng mấy?")
    assert len(counted["kwargs"]) == 1
    assert "加" not in data["answer"] and "đếm từng cái kẹo" in data["answer"]



# --- Instant hints for one-step sums (no LLM) ---------------------------------------------------------------------
def _turn(problem, level, hints=3):
    return hw.Turn("math", problem, level, hints)


@pytest.mark.parametrize("op", ["+", "-", "x", ":"])
def test_instant_hints_never_give_the_answer_away(calculator, op):
    checked = 0
    for a in range(0, 41):
        for b in range(0, 13):
            problem = f"{a} {op} {b} = ?"
            expected = hw.expected_answer(problem)
            if expected is None:
                continue
            for level in (1, 2, 3):
                text = hw.template_reply(_turn(problem, level), expected)
                if text is None:
                    continue
                checked += 1
                assert not hw.leaks_answer(text, problem, expected), (problem, level, text)
    assert checked > 300


def test_instant_solution_states_the_checked_answer(calculator):
    expected = hw.expected_answer("5 + 3 bằng mấy?")
    text = hw.template_reply(_turn("5 + 3 bằng mấy?", 4), expected)
    assert "5 + 3 = 8" in text and "6, 7, 8" in text


@pytest.mark.parametrize("problem", ["3/4 + 1/4 = ?", "2 + 3 x 4 = ?", "7 : 2 = ?", "3 - 5 = ?"])
def test_instant_hints_leave_harder_sums_to_the_llm(calculator, problem):
    expected = hw.expected_answer(problem)
    assert hw.template_reply(_turn(problem, 1), expected) is None


async def test_simple_sum_is_coached_without_any_llm_call(app_client, calculator, counted, monkeypatch):
    monkeypatch.setattr(settings, "kid_instant_math_hints", True)
    headers = await _login(app_client, grade=1)

    first = await _ask(app_client, headers, "5 + 3 bằng mấy?")
    assert first["intent"] == "homework_hint" and first["answer"].startswith("💡 Gợi ý 1/3:")
    assert "ngón tay" in first["answer"] and "8" not in first["answer"].split(":", 1)[1]

    history = [{"role": "user", "content": "5 + 3 bằng mấy?"}, {"role": "assistant", "content": first["answer"]}]
    wrong = await _ask(app_client, headers, "7", history)
    assert wrong["answer"].startswith("💡 Gợi ý 2/3:") and hw.WRONG_PREFIX in wrong["answer"]

    history += [{"role": "user", "content": "7"}, {"role": "assistant", "content": wrong["answer"]}]
    right = await _ask(app_client, headers, "8", history)
    assert right["intent"] == "homework_correct"

    assert counted["kwargs"] == [] and counted["searches"] == 0      # instant: no LLM, no textbook search


async def test_word_problem_first_hint_is_instant_then_the_llm_helps(app_client, calculator, counted, monkeypatch):
    monkeypatch.setattr(settings, "kid_instant_math_hints", True)
    monkeypatch.setattr(settings, "kid_instant_first_hint", True)
    headers = await _login(app_client)
    problem = "Lan có 15 cái kẹo, cho Hoa 7 cái. Hỏi Lan còn mấy cái kẹo?"
    first = await _ask(app_client, headers, problem)
    assert first["intent"] == "homework_hint"
    assert first["answer"] == f"💡 Gợi ý 1/3:\n{hw.FIRST_READING_HINT}"
    assert counted["kwargs"] == []                                   # hint 1: no LLM

    history = [{"role": "user", "content": problem}, {"role": "assistant", "content": first["answer"]}]
    second = await _ask(app_client, headers, "gợi ý tiếp", history)
    assert second["answer"].startswith("💡 Gợi ý 2/3:")
    assert len(counted["kwargs"]) == 1                               # hint 2: the LLM


async def test_word_problem_attempt_is_still_judged_by_the_llm(app_client, calculator, counted, monkeypatch):
    monkeypatch.setattr(settings, "kid_instant_math_hints", True)
    monkeypatch.setattr(settings, "kid_instant_first_hint", True)
    headers = await _login(app_client)
    problem = "Lan có 15 cái kẹo, cho Hoa 7 cái. Hỏi Lan còn mấy cái kẹo?"
    history = [{"role": "user", "content": problem},
               {"role": "assistant", "content": f"💡 Gợi ý 1/3:\n{hw.FIRST_READING_HINT}"}]
    counted["replies"] = ["ĐÚNG\nLan còn 8 cái kẹo."]
    data = await _ask(app_client, headers, "8 cái", history)
    assert data["intent"] == "homework_correct" and len(counted["kwargs"]) == 1


# --- Arithmetic without the SymPy sandbox (it can take seconds to start on a busy machine) -------------------------
@pytest.fixture
def broken_sandbox(monkeypatch):
    calls = []

    def evaluate(expression, timeout_s=None):
        calls.append(expression)
        return MathResult(ok=False, expression=expression, error="Timed out after 3.0s")

    monkeypatch.setattr(hw.math_tool, "evaluate", evaluate)
    return calls


@pytest.mark.parametrize("problem, answer", [
    ("5 + 3 bằng mấy?", Fraction(8)), ("15 - 7 = ?", Fraction(8)), ("8 x 7 = ?", Fraction(56)),
    ("56 : 8 = ?", Fraction(7)), ("Bài 3: 45 + 27 = ?", Fraction(72)), ("2,5 + 1,5 = ?", Fraction(4)),
    ("(3 + 4) x 2 = ?", Fraction(14)), ("10 : 4 = ?", Fraction(5, 2)), ("3/4 + 1/4 = ?", Fraction(1)),
    ("125 × 4 = ?", Fraction(500)), ("3 - 5 = ?", Fraction(-2)),
])
def test_plain_arithmetic_needs_no_sandbox(broken_sandbox, problem, answer):
    expected = hw.expected_answer(problem)
    assert expected is not None and expected.values == frozenset({answer})
    assert broken_sandbox == []


@pytest.mark.parametrize("problem", ["8 : 0 = ?", "Lan có 15 cái kẹo, cho Hoa 7 cái. Hỏi Lan còn mấy cái?"])
def test_no_answer_when_it_cannot_be_computed(broken_sandbox, problem):
    assert hw.expected_answer(problem) is None


@pytest.mark.parametrize("expression", ["2 ** 99999", "__import__('os')", "abs(-3)", "9" * 20 + " * 9", "a + 1"])
def test_quick_eval_refuses_anything_but_plain_arithmetic(expression):
    assert hw._quick_eval(expression) is None


async def test_correct_answer_is_recognised_even_when_the_sandbox_is_down(app_client, broken_sandbox, counted,
                                                                           monkeypatch):
    """The bug seen live: SymPy timed out, so "8" for "5 + 3" was judged by the LLM — and judged wrong."""
    monkeypatch.setattr(settings, "kid_instant_math_hints", True)
    headers = await _login(app_client, grade=1)
    first = await _ask(app_client, headers, "5 + 3 bằng mấy?")
    history = [{"role": "user", "content": "5 + 3 bằng mấy?"}, {"role": "assistant", "content": first["answer"]}]
    data = await _ask(app_client, headers, "8", history)
    assert data["intent"] == "homework_correct"
    assert counted["kwargs"] == []
