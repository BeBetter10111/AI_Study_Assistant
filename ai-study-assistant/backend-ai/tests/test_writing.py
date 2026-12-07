"""Viết đoạn văn: the deterministic checks, the guard on the model's ideas, the parent's report and the endpoints."""
import uuid

import pytest
from sqlalchemy import select

import app.core.database as coredb
from app.api.endpoints import kids_writing
from app.api.security.rate_limiter import limiter
from app.kids import skill_report
from app.kids import writing as wr
from app.models.models import SkillAttempt

PW = "firstpassword1"
GOOD = ("Nhà em có một con mèo tên là Mướp. Bộ lông của nó màu vàng óng. Mướp thích ăn cá kho. "
        "Buổi trưa, nó hay nằm ngủ bên bậc cửa. Em rất yêu chú mèo nhỏ của mình.")


@pytest.fixture(autouse=True)
def _no_rate_limit(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)


def test_prompts_are_well_formed_and_by_grade():
    assert {p.grade for p in wr.PROMPTS.values()} == {2, 3, 4, 5}
    for p in wr.PROMPTS.values():
        assert 2 <= p.min_sentences <= p.max_sentences and len(p.ideas) >= 3
    assert wr.prompts_for_grade(1) == []
    three = wr.prompts_for_grade(3)
    assert {p.grade for p in three} == {2, 3} and three[0].grade == 3
    assert {p.grade for p in wr.prompts_for_grade(9)} == {2, 3, 4, 5}


@pytest.mark.parametrize("word, code", [
    ("ciến", "tv_c_k"), ("kái", "tv_c_k"), ("ghà", "tv_g_gh"), ("gế", "tv_g_gh"), ("nge", "tv_ng_ngh"),
    ("nghà", "tv_ng_ngh"), ("Ngỉ", "tv_ng_ngh"),
])
def test_misspelling_found(word, code):
    assert wr.misspelling(word) == code


@pytest.mark.parametrize("word", ["kiến", "cá", "ghế", "gà", "gì", "gió", "nghe", "ngày", "kĩ", "kỷ", "khỏe",
                                  "chim", "quả", "cây", "ngủ", "đi"])
def test_right_spelling_not_flagged(word):
    assert wr.misspelling(word) is None


def test_a_good_paragraph_passes_every_check():
    rv = wr.review(wr.PROMPTS["wr_vat_nuoi"], GOOD)
    assert rv.sentences == 5 and rv.passed == len(wr.CHECK_CODES) and rv.issues == 0
    assert wr.earns_star(wr.PROMPTS["wr_vat_nuoi"], rv)


def test_checks_name_what_to_fix():
    text = ("Nhà em có con mèo. con mèo rất ngoan\nCon mèo rất thích ăn cá. Con mèo rất hay ngủ. "
            "Con mèo rất đáng yêu. Em nge nó kêu.")
    rv = wr.review(wr.PROMPTS["wr_vat_nuoi"], text)
    checks = {c.code: c for c in rv.checks}
    assert checks["tv_write_length"].ok
    form = checks["tv_write_form"].notes
    assert any("Câu 2 chưa viết hoa" in n for n in form) and any("Câu 2 chưa có dấu" in n for n in form)
    assert any("“nge”" in n for n in checks["tv_write_spelling"].notes)
    words = " ".join(checks["tv_write_words"].notes)
    assert "“con mèo”" in words and "“rất”" in words
    assert not wr.earns_star(wr.PROMPTS["wr_vat_nuoi"], rv)


def test_too_few_sentences_and_run_on():
    rv = wr.review(wr.PROMPTS["wr_truong"], "Sáng nay " + "em đi học " * 12 + "rất vui.")
    checks = {c.code: c for c in rv.checks}
    assert not checks["tv_write_length"].ok and "em mới viết 1 câu" in checks["tv_write_length"].notes[0]
    assert any("dài quá" in n for n in checks["tv_write_form"].notes)


def test_model_ideas_are_guarded():
    raw = ("KHEN: Em tả bộ lông màu vàng óng rất hay!\n"
           "HỎI: Mướp thích chơi trò gì?\n"
           "HỎI: Em viết thêm: \"Mướp có đôi mắt tròn xoe như hai hòn bi ve\"?\n"   # a sentence to copy
           "HỎI: Viết thêm một câu về cái đuôi.\n"                                  # not a question
           "Đây là đoạn văn sửa lại: Nhà em có con mèo rất đẹp.\n"                  # not in the format
           "- HỎI: Khi em đi học về, Mướp làm gì?\n"
           "HỎI: Em thấy thế nào khi ôm Mướp?\nHỎI: Một câu hỏi thứ tư?")
    praise, questions = wr.parse_ideas(raw, GOOD)
    assert praise.startswith("Em tả bộ lông")
    assert questions == ["Mướp thích chơi trò gì?", "Khi em đi học về, Mướp làm gì?", "Em thấy thế nào khi ôm Mướp?"]
    # quoting the child's own words is fine
    assert not wr.writes_for_child("Câu “Bộ lông của nó màu vàng óng” rất hay?", GOOD)


def test_report_names_the_writing_skill():
    report = skill_report.build([("tv_write_form", False, "writing", True, 3)])
    line = report.skills[0]
    assert line.label == "Viết đoạn văn: viết hoa, dấu câu"
    assert line.top_mistake["label"] == "quên viết hoa đầu câu hoặc quên dấu chấm"
    assert "đọc to" in line.top_mistake["tip"]


async def _register(client, name, grade):
    res = await client.post("/api/auth/register",
                            json={"username": name, "email": f"{name}@example.com", "password": PW})
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    await client.patch("/api/auth/me", headers=headers, json={"grade_level": grade})
    uid = (await client.get("/api/auth/me", headers=headers)).json()["id"]
    return headers, uuid.UUID(uid)


async def test_check_with_the_model_then_hand_in(app_client, monkeypatch):
    calls = []

    def fake_llm(prompt, system_prompt, temperature=0.2, max_tokens=512):
        calls.append((prompt, system_prompt))
        return "KHEN: Em tả bộ lông rất hay!\nHỎI: Mướp thích chơi trò gì?\nHỎI: Viết lại đoạn văn như sau."

    monkeypatch.setattr(kids_writing.llm_engine, "generate_rag_response_strict", fake_llm)
    headers, uid = await _register(app_client, "kidwr1", 2)
    prompts = (await app_client.get("/api/kids/writing/prompts", headers=headers)).json()
    assert {p["grade"] for p in prompts} == {2} and all(p["last_passed"] is None for p in prompts)
    assert (await app_client.post("/api/kids/writing/check", headers=headers,
                                  json={"prompt": "wr_truong", "text": GOOD})).status_code == 404    # lớp 5

    draft = "Nhà em có con mèo. con mèo rất ngoan"
    fb = (await app_client.post("/api/kids/writing/check", headers=headers,
                                json={"prompt": "wr_vat_nuoi", "text": draft})).json()
    assert fb["ai"] and fb["praise"] == "Em tả bộ lông rất hay!" and fb["questions"] == ["Mướp thích chơi trò gì?"]
    assert not next(c for c in fb["checks"] if c["code"] == "tv_write_form")["ok"]
    assert "KHÔNG viết hộ" in calls[0][1]
    assert draft in calls[0][0]

    async with coredb.async_session() as s:          # a check stores nothing
        assert not (await s.execute(select(SkillAttempt).where(SkillAttempt.user_id == uid))).scalars().all()

    done = (await app_client.post("/api/kids/writing/done", headers=headers,
                                  json={"prompt": "wr_vat_nuoi", "text": GOOD})).json()
    assert done["star"] and done["passed"] == done["total"] == len(wr.CHECK_CODES)
    async with coredb.async_session() as s:
        attempts = (await s.execute(select(SkillAttempt).where(SkillAttempt.user_id == uid))).scalars().all()
    assert {a.skill for a in attempts} == set(wr.CHECK_CODES) and {a.source for a in attempts} == {"writing"}
    assert all(a.question == "wr_vat_nuoi" and a.is_correct for a in attempts)

    listed = {p["id"]: p for p in (await app_client.get("/api/kids/writing/prompts", headers=headers)).json()}
    assert listed["wr_vat_nuoi"]["last_passed"] == len(wr.CHECK_CODES) and listed["wr_do_choi"]["last_passed"] is None


async def test_model_down_uses_the_task_questions(app_client, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr(kids_writing.llm_engine, "generate_rag_response_strict", broken)
    headers, _ = await _register(app_client, "kidwr2", 3)
    fb = (await app_client.post("/api/kids/writing/check", headers=headers,
                                json={"prompt": "wr_vat_nuoi", "text": GOOD})).json()
    assert not fb["ai"] and fb["praise"] and fb["questions"]
    assert all(q in wr.PROMPTS["wr_vat_nuoi"].ideas for q in fb["questions"])


async def test_safety_screen_comes_first(app_client, monkeypatch):
    monkeypatch.setattr(kids_writing.llm_engine, "generate_rag_response_strict",
                        lambda *a, **k: pytest.fail("the model must not see this text"))
    headers, uid = await _register(app_client, "kidwr3", 3)
    fb = (await app_client.post("/api/kids/writing/check", headers=headers,
                                json={"prompt": "wr_nguoi_than", "text": "Em muốn tự tử vì buồn quá."})).json()
    assert fb["safety"] and "111" in fb["safety"] and fb["checks"] == []
    done = (await app_client.post("/api/kids/writing/done", headers=headers,
                                  json={"prompt": "wr_nguoi_than", "text": "Em muốn tự tử vì buồn quá."})).json()
    assert done["safety"] and not done["star"]
    async with coredb.async_session() as s:
        assert not (await s.execute(select(SkillAttempt).where(SkillAttempt.user_id == uid))).scalars().all()

    fb = (await app_client.post("/api/kids/writing/check", headers=headers, json={
        "prompt": "wr_nguoi_than", "text": GOOD + " Số điện thoại của mẹ em là 0912345678."})).json()
    assert fb["safety"] and fb["checks"] and not fb["ai"]                 # feedback, but no model call
