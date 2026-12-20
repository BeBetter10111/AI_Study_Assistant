"""Chính tả: the item bank, sessions that bring missed words back, marking, and the endpoints."""
import json
import random
import unicodedata
import uuid

import pytest
from sqlalchemy import select

import app.core.database as coredb
from app.api.security.rate_limiter import limiter
from app.kids import skill_report, spelling, tv_practice
from app.models.models import SkillAttempt

PW = "firstpassword1"


@pytest.fixture(autouse=True)
def _no_rate_limit(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)


# --- the bank --------------------------------------------------------------------------------------------------------
def test_item_ids_are_unique_and_fit_the_attempt_columns():
    ids = [it.id for t in spelling.TOPICS.values() for it in t.items]
    assert len(ids) == len(set(ids)) == len(spelling.ITEMS)
    assert all(len(i) <= 40 for i in ids)
    assert all(it.answer in it.options and it.text.count(spelling.GAP) == 1 for it in spelling.ITEMS.values())
    assert all(len(t.items) >= 8 for t in spelling.TOPICS.values())


@pytest.mark.parametrize("code, rule_letter, other", [("tv_c_k", "k", "c"), ("tv_g_gh", "gh", "g"),
                                                      ("tv_ng_ngh", "ngh", "ng")])
def test_grade_1_items_follow_the_i_e_e_rule(code, rule_letter, other):
    for it in spelling.TOPICS[code].items:
        after = unicodedata.normalize("NFD", it.text.split(spelling.GAP)[1])[0].lower()
        expected = rule_letter if after in "ie" else other     # ê decomposes to e + circumflex
        assert it.answer == expected, it.text


def test_letter_items_spell_a_whole_word_and_choices_differ():
    for it in spelling.ITEMS.values():
        assert len(set(it.options)) == len(it.options)
        assert spelling.GAP not in it.full


def test_topics_follow_the_grade():
    assert {t.code for t in spelling.topics_for_grade(1)} == {"tv_c_k", "tv_g_gh", "tv_ng_ngh"}
    assert "tv_ch_tr" in {t.code for t in spelling.topics_for_grade(2)}
    assert len(spelling.topics_for_grade(5)) == len(spelling.TOPICS)


# --- topic files ----------------------------------------------------------------------------------------------------
def _letters(**change):
    t = {"code": "tv_thu", "title": "c hay k?", "label": "Chính tả: c / k", "rule": "k trước i, e, ê.",
         "parent_tip": "Ôn quy tắc.", "mistake": "viết sai c / k", "options": ["c", "k"],
         "items": [["thước _ẻ", "k"], ["_on cá", "c"]]}
    t.update(change)
    return t


def _words():
    return {"code": "tv_dau", "title": "hỏi hay ngã?", "label": "Chính tả: dấu", "rule": "Nghĩ nghĩa của từ.",
            "parent_tip": "Ôn mẹo.", "mistake": "viết sai dấu", "items": [["Bé uống _ mỗi sáng.", "sữa", "sửa"]]}


def _write(tmp_path, topics, grade=1, text=None):
    (tmp_path / f"lop{grade}.json").write_text(
        text if text is not None else tv_practice.dump_topics(grade, topics), encoding="utf-8")
    return tmp_path


def test_load_topics_from_files(tmp_path):
    _write(tmp_path, [_words()], grade=2)
    _write(tmp_path, [_letters()], grade=1)
    letters, words = tv_practice.load_topics(tmp_path, need_gap=True)
    assert (letters.code, letters.grade, words.code, words.grade) == ("tv_thu", 1, "tv_dau", 2)
    assert letters.items[0] == tv_practice.Item("tv_thu:0", "tv_thu", "thước _ẻ", ("c", "k"), "k")
    assert words.items[0].options == ("sữa", "sửa") and words.items[0].answer == "sữa"
    assert json.loads(tv_practice.dump_topics(1, [_letters()]))["topics"][0] == _letters()   # the writer round-trips


@pytest.mark.parametrize("topic, message", [
    (_letters(code="C hay K"), "code"),
    (_letters(rule=""), "rule"),
    (_letters(colour="red"), "unknown field"),
    (_letters(options=["c"]), "options"),
    (_letters(items=[]), "non-empty"),
    (_letters(items=[["thước _ẻ", "kh"]]), "not one of the options"),
    (_letters(items=[["thước _ẻ", "k", "c"]]), r"\[text, answer\]"),
    (_letters(items=[["thước kẻ", "k"]]), "exactly one"),
    (_letters(items=[["thước _ẻ", "k"], ["thước _ẻ", "k"]]), "already in this topic"),
    (_letters(items=[["thước _ẻ ", "k"]]), "spaces"),
    ({**_words(), "items": [["Bé uống _ mỗi sáng.", "sữa"]]}, "right, wrong"),
    ({**_words(), "items": [["Bé uống _ mỗi sáng.", "sữa", "sữa"]]}, "differ"),
])
def test_a_broken_topic_names_file_topic_and_item(tmp_path, topic, message):
    _write(tmp_path, [topic])
    with pytest.raises(tv_practice.BankFileError, match=message) as err:
        tv_practice.load_topics(tmp_path, need_gap=True)
    assert "lop1.json" in str(err.value)


def test_a_broken_topic_file(tmp_path):
    _write(tmp_path, [_letters()])
    _write(tmp_path, [_letters()], grade=2)
    with pytest.raises(tv_practice.BankFileError, match="already used in lop1.json"):
        tv_practice.load_topics(tmp_path)
    _write(tmp_path, [], grade=2, text="{")
    with pytest.raises(tv_practice.BankFileError, match="not valid JSON"):
        tv_practice.load_topics(tmp_path)
    _write(tmp_path, [], grade=2, text='{"grade": 3, "topics": []}')
    with pytest.raises(tv_practice.BankFileError, match="grade"):
        tv_practice.load_topics(tmp_path)


# --- sessions --------------------------------------------------------------------------------------------------------
def test_session_without_history_mixes_the_grade_topics():
    items = spelling.build_session(2, None, rng=random.Random(1))
    assert len(items) == spelling.SESSION_SIZE and len({it.id for it in items}) == len(items)
    assert len({it.skill for it in items}) >= 4
    assert all(spelling.TOPICS[it.skill].grade <= 2 for it in items)


def test_session_on_one_topic_and_unknown_topics():
    items = spelling.build_session(3, "tv_s_x", rng=random.Random(2))
    assert {it.skill for it in items} == {"tv_s_x"}
    with pytest.raises(KeyError):
        spelling.build_session(1, "tv_ch_tr")
    with pytest.raises(KeyError):
        spelling.build_session(5, "nope")


def test_missed_words_come_back_until_they_are_right():
    history = [  # newest first
        ("tv_ch_tr", "tv_ch_tr:0", True),     # missed below, put right since: not again
        ("tv_ch_tr", "tv_ch_tr:0", False),
        ("tv_s_x", "tv_s_x:3", False),
        ("tv_l_n", "tv_l_n:5", False),
    ]
    assert spelling.missed_lately(history) == ["tv_s_x:3", "tv_l_n:5"]
    for seed in range(5):
        ids = {it.id for it in spelling.build_session(2, None, history, random.Random(seed))}
        assert {"tv_s_x:3", "tv_l_n:5"} <= ids
    only_ch_tr = spelling.build_session(2, "tv_ch_tr", history, random.Random(0))
    assert all(it.skill == "tv_ch_tr" for it in only_ch_tr)


def test_weak_topics_get_more_items():
    history = [("tv_l_n", f"tv_l_n:{i}", i < 2) for i in range(6)]      # 2/6 right: weak, 4 words missed
    assert spelling.topic_states(history)["tv_l_n"].weak
    for seed in range(5):
        items = spelling.build_session(2, None, history, random.Random(seed))
        # the 4 missed words again, then 40 % of the other 6 from the weak topic; a plain mix gives 1 or 2
        assert sum(it.skill == "tv_l_n" for it in items) >= 6


# --- marking ---------------------------------------------------------------------------------------------------------
def test_mark_and_messages():
    marked = spelling.mark([("tv_ch_tr:0", "tr"), ("tv_ch_tr:1", "tr"), ("tv_ch_tr:2", None)])
    assert [m.correct for m in marked] == [True, False, False]
    assert marked[1].item.full == "cái chổi"
    with pytest.raises(ValueError):
        spelling.mark([("tv_x:1", "a")])
    assert "cả 10" in spelling.message(10, 10) and spelling.earns_star(8, 10) and not spelling.earns_star(7, 10)


def test_parent_report_labels_spelling_skills():
    report = skill_report.build([("tv_ch_tr", False, "spelling", True, 3), ("tv_ch_tr", True, None, True, 1)])
    line = report.skills[0]
    assert line.label == "Chính tả: ch / tr" and line.status == "weak"
    assert line.top_mistake["label"] == "viết sai ch / tr" and "ch" in line.top_mistake["tip"]
    assert "ch / tr" in report.highlights[0]


# --- endpoints -------------------------------------------------------------------------------------------------------
async def _register(client, name, grade):
    res = await client.post("/api/auth/register",
                            json={"username": name, "email": f"{name}@example.com", "password": PW})
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    await client.patch("/api/auth/me", headers=headers, json={"grade_level": grade})
    uid = (await client.get("/api/auth/me", headers=headers)).json()["id"]
    return headers, uuid.UUID(uid)


async def test_topics_follow_the_grade_and_adults_are_refused(app_client):
    headers, _ = await _register(app_client, "kidsp1", 1)
    topics = (await app_client.get("/api/kids/spelling/topics", headers=headers)).json()
    assert {t["code"] for t in topics} == {"tv_c_k", "tv_g_gh", "tv_ng_ngh"}
    assert all(t["answered"] == 0 and t["accuracy"] is None for t in topics)
    res = await app_client.post("/api/kids/spelling/start", headers=headers, json={"topic": "tv_ch_tr"})
    assert res.status_code == 404

    res = await app_client.post("/api/auth/register",
                                json={"username": "adultsp", "email": "adultsp@example.com", "password": PW})
    adult = {"Authorization": f"Bearer {res.json()['access_token']}"}
    assert (await app_client.get("/api/kids/spelling/topics", headers=adult)).status_code == 403


async def test_session_marking_storage_and_missed_words_again(app_client):
    headers, uid = await _register(app_client, "kidsp2", 2)
    session = (await app_client.post("/api/kids/spelling/start", headers=headers,
                                     json={"topic": "tv_ch_tr"})).json()
    items = session["items"]
    assert len(items) == spelling.SESSION_SIZE and all(set(it["options"]) == {"ch", "tr"} for it in items)
    assert all(it["rule"] for it in items)

    wrong = next(o for o in items[0]["options"] if o != items[0]["answer"])
    answers = [{"id": items[0]["id"], "given": wrong}, {"id": items[1]["id"], "given": None}]
    answers += [{"id": it["id"], "given": it["answer"]} for it in items[2:]]
    result = (await app_client.post("/api/kids/spelling/finish", headers=headers, json={"answers": answers})).json()
    assert result["correct"] == spelling.SESSION_SIZE - 2 and result["total"] == spelling.SESSION_SIZE
    assert result["star"] is True
    assert [m["id"] for m in result["missed"]] == [items[0]["id"], items[1]["id"]]
    assert spelling.GAP not in result["missed"][0]["full"]

    async with coredb.async_session() as s:
        attempts = (await s.execute(select(SkillAttempt).where(SkillAttempt.user_id == uid))).scalars().all()
    assert len(attempts) == spelling.SESSION_SIZE - 1          # the skipped one is not an attempt
    assert {a.source for a in attempts} == {"spelling"} and {a.skill for a in attempts} == {"tv_ch_tr"}
    bad = next(a for a in attempts if not a.is_correct)
    assert bad.question == items[0]["id"] and bad.error_code == "spelling" and bad.given != bad.expected

    topics = {t["code"]: t for t in (await app_client.get("/api/kids/spelling/topics", headers=headers)).json()}
    assert topics["tv_ch_tr"]["answered"] == spelling.SESSION_SIZE - 1
    again = (await app_client.post("/api/kids/spelling/start", headers=headers, json={})).json()
    assert items[0]["id"] in {it["id"] for it in again["items"]}


async def test_finish_rejects_unknown_items(app_client):
    headers, _ = await _register(app_client, "kidsp3", 3)
    res = await app_client.post("/api/kids/spelling/finish", headers=headers,
                                json={"answers": [{"id": "tv_nope:1", "given": "a"}]})
    assert res.status_code == 422
