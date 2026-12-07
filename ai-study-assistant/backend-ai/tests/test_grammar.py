"""Luyện từ và câu: the item bank, the grade split, the parent's report and the shared endpoints."""
import random
import uuid

import pytest
from sqlalchemy import select

import app.core.database as coredb
from app.api.security.rate_limiter import limiter
from app.kids import grammar, skill_report, spelling
from app.kids import tv_practice as tv
from app.models.models import SkillAttempt

PW = "firstpassword1"
BANK = grammar.BANK


@pytest.fixture(autouse=True)
def _no_rate_limit(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)


def test_bank_is_well_formed():
    assert all(len(i) <= 40 for i in grammar.ITEMS)
    assert not set(grammar.TOPICS) & set(spelling.TOPICS)
    for t in grammar.TOPICS.values():
        assert len(t.items) >= 8 and t.ask and t.mistake and t.parent_tip
        for it in t.items:
            marked, gap = it.text.count(tv.MARK) == 2, tv.GAP in it.text
            assert marked or gap or t.code.startswith("tv_sentence"), it.text
            assert it.answer in it.options


def test_word_kinds_become_parts_of_speech_from_grade_4():
    def codes(grade):
        return {t.code for t in BANK.topics_for_grade(grade)}
    assert codes(1) == set()
    assert codes(2) == {"tv_word_kind", "tv_sentence_23", "tv_punct_end", "tv_antonym"}
    assert {"tv_sentence_kind", "tv_comma", "tv_synonym", "tv_word_kind"} <= codes(3)
    assert "tv_pos" in codes(4) and "tv_word_kind" not in codes(4) and "tv_sentence_23" not in codes(5)
    assert codes(8) == codes(5)
    # same sentences, the part of speech matching the kind
    kinds = {it.text: it.answer for it in grammar.TOPICS["tv_word_kind"].items}
    pos = {it.text: it.answer for it in grammar.TOPICS["tv_pos"].items}
    assert all(pos[text] == {"sự vật": "danh từ", "hoạt động": "động từ", "đặc điểm": "tính từ"}[k]
               for text, k in kinds.items())


def test_grade_1_has_no_session():
    with pytest.raises(KeyError):
        BANK.build_session(1, None)


def test_session_and_full_text():
    items = BANK.build_session(3, None, rng=random.Random(4))
    assert len(items) == tv.SESSION_SIZE and len({it.skill for it in items}) >= 5
    first = grammar.ITEMS["tv_word_kind:0"]
    assert first.full == "Chú mèo nằm sưởi nắng. → sự vật"
    assert grammar.ITEMS["tv_punct_end:0"].full == "Bạn tên là gì?"


def test_report_labels_and_tips():
    report = skill_report.build([("tv_pos", False, "word_sentence", True, 4), ("tv_pos", True, None, True, 1)])
    line = report.skills[0]
    assert line.label == "Từ và câu: danh từ, động từ, tính từ" and line.status == "weak"
    assert line.top_mistake["label"] == "nhầm danh từ, động từ, tính từ" and "ba màu" in line.top_mistake["tip"]
    assert "nhầm danh từ" in report.highlights[0]


async def _register(client, name, grade):
    res = await client.post("/api/auth/register",
                            json={"username": name, "email": f"{name}@example.com", "password": PW})
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    await client.patch("/api/auth/me", headers=headers, json={"grade_level": grade})
    uid = (await client.get("/api/auth/me", headers=headers)).json()["id"]
    return headers, uuid.UUID(uid)


async def test_endpoints_store_and_bring_back_missed_items(app_client):
    headers, uid = await _register(app_client, "kidgr1", 4)
    topics = {t["code"] for t in (await app_client.get("/api/kids/words/topics", headers=headers)).json()}
    assert "tv_pos" in topics and "tv_word_kind" not in topics

    session = (await app_client.post("/api/kids/words/start", headers=headers, json={"topic": "tv_pos"})).json()
    items = session["items"]
    assert all(it["ask"] and set(it["options"]) == {"danh từ", "động từ", "tính từ"} for it in items)
    wrong = next(o for o in items[0]["options"] if o != items[0]["answer"])
    answers = [{"id": items[0]["id"], "given": wrong}] + [{"id": it["id"], "given": it["answer"]} for it in items[1:]]
    result = (await app_client.post("/api/kids/words/finish", headers=headers, json={"answers": answers})).json()
    assert result["correct"] == len(items) - 1 and result["missed"][0]["full"].endswith("→ " + items[0]["answer"])

    async with coredb.async_session() as s:
        attempts = (await s.execute(select(SkillAttempt).where(SkillAttempt.user_id == uid))).scalars().all()
    assert {a.source for a in attempts} == {"words"} and {a.skill for a in attempts} == {"tv_pos"}
    assert next(a for a in attempts if not a.is_correct).error_code == "word_sentence"

    again = (await app_client.post("/api/kids/words/start", headers=headers, json={})).json()
    assert items[0]["id"] in {it["id"] for it in again["items"]}

    # items of one bank are not accepted by the other; unknown banks are not routes
    res = await app_client.post("/api/kids/spelling/finish", headers=headers,
                                json={"answers": [{"id": items[0]["id"], "given": "x"}]})
    assert res.status_code == 422
    assert (await app_client.get("/api/kids/maths/topics", headers=headers)).status_code in (404, 422)


async def test_grade_1_has_no_words_session(app_client):
    headers, _ = await _register(app_client, "kidgr2", 1)
    assert (await app_client.get("/api/kids/words/topics", headers=headers)).json() == []
    assert (await app_client.post("/api/kids/words/start", headers=headers, json={})).status_code == 404
