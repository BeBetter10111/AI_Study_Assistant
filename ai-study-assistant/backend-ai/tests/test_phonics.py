"""Học vần (lớp 1): the item bank, what is read aloud, the "nghe và chọn" topic, and the endpoints."""
import unicodedata
import uuid

import pytest

from app.api.security.rate_limiter import limiter
from app.kids import grammar, phonics, reading, skill_report, spelling, tv_practice

PW = "firstpassword1"
TONES = {"̀": "dấu huyền", "́": "dấu sắc", "̉": "dấu hỏi", "̃": "dấu ngã", "̣": "dấu nặng"}


@pytest.fixture(autouse=True)
def _no_rate_limit(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)


def _tone(word: str) -> str:
    marks = [TONES[c] for c in unicodedata.normalize("NFD", word) if c in TONES]
    assert len(marks) <= 1, word
    return marks[0] if marks else "không dấu"


# --- the bank --------------------------------------------------------------------------------------------------------
def test_bank_is_lop1_only_and_does_not_clash_with_other_banks():
    assert {t.code for t in phonics.BANK.topics_for_grade(1)} == {
        "tv_am_dau", "tv_van", "tv_dau_thanh", "tv_ghep_tieng", "tv_nghe_chon"}
    assert phonics.BANK.topics_for_grade(2) == []
    assert not set(phonics.TOPICS) & (set(spelling.TOPICS) | set(grammar.TOPICS) | set(reading.TOPICS))
    assert all(len(t.items) >= 20 for t in phonics.TOPICS.values())
    assert all(len(it.id) <= 40 and len(it.skill) <= 32 for it in phonics.ITEMS.values())


def test_every_item_is_read_aloud_and_starts_with_a_picture():
    for it in phonics.ITEMS.values():
        said = phonics.BANK.say_for(it)
        assert said and "{" not in said and "*" not in said, it.id
        if it.skill != "tv_ghep_tieng":
            assert not it.text[0].isalpha(), it.id          # an emoji: a child who cannot read sees what it is


def test_marked_word_answers_are_right():
    for it in phonics.TOPICS["tv_dau_thanh"].items:
        assert _tone(tv_practice.marked_word(it.text)) == it.answer, it.id
    for it in phonics.TOPICS["tv_am_dau"].items:
        assert tv_practice.marked_word(it.text).startswith(it.answer), it.id
    for it in phonics.TOPICS["tv_van"].items:
        word = unicodedata.normalize("NFD", tv_practice.marked_word(it.text))
        bare = unicodedata.normalize("NFC", "".join(c for c in word if c not in TONES))
        assert bare.endswith(it.answer), it.id


def test_put_together_items_match_their_parts():
    for it in phonics.TOPICS["tv_ghep_tieng"].items:
        parts = it.text.split(" + ")
        tone = parts.pop() if parts[-1] in TONES.values() else "không dấu"
        assert _tone(it.answer) == tone, it.id
        bare = unicodedata.normalize("NFC", "".join(
            c for c in unicodedata.normalize("NFD", it.answer) if c not in TONES))
        assert bare == "".join(parts), it.id


def test_listen_items_say_the_word_without_its_picture():
    topic = phonics.TOPICS["tv_nghe_chon"]
    assert topic.listen and not phonics.TOPICS["tv_van"].listen
    for it in topic.items:
        picture, word = it.text.split(" ")
        assert word == it.answer and phonics.BANK.say_for(it) == it.text


def test_spelling_reads_the_word_written_right():
    it = spelling.ITEMS["tv_c_k:0"]
    assert spelling.BANK.say_for(it) == "thước kẻ"
    assert grammar.BANK.say_for(next(iter(grammar.ITEMS.values()))) is None


# --- say / listen in topic files ------------------------------------------------------------------------------------
def _topic(**change):
    t = {"code": "tv_thu", "title": "Vần", "label": "Học vần: vần", "rule": "Bỏ âm đầu.", "parent_tip": "Tách tiếng.",
         "mistake": "nhầm vần", "items": [["🐱 con *mèo*", "eo", "ao"]]}
    t.update(change)
    return t


def _load(tmp_path, topic):
    (tmp_path / "lop1.json").write_text(tv_practice.dump_topics(1, [topic]), encoding="utf-8")
    return tv_practice.load_topics(tmp_path)


def test_say_template_is_checked_on_load(tmp_path):
    (t,) = _load(tmp_path, _topic(say="Tiếng {word} có vần gì?"))
    assert t.say == "Tiếng {word} có vần gì?" and not t.listen
    assert tv_practice.say_text(t.say, t.items[0]) == "Tiếng mèo có vần gì?"
    with pytest.raises(tv_practice.BankFileError, match="cannot be read"):
        _load(tmp_path, _topic(say="Tiếng {chu} có vần gì?"))
    with pytest.raises(tv_practice.BankFileError, match="cannot be read"):
        _load(tmp_path, _topic(say="{word}", items=[["🐱 mèo", "mèo", "méo"]]))
    with pytest.raises(tv_practice.BankFileError, match="needs say"):
        _load(tmp_path, _topic(listen=True))
    with pytest.raises(tv_practice.BankFileError, match="true or false"):
        _load(tmp_path, _topic(say="{text}", listen="yes"))


def test_parent_report_labels_phonics_skills():
    report = skill_report.build([("tv_dau_thanh", False, "phonics", True, 3), ("tv_dau_thanh", True, None, True, 1)])
    line = report.skills[0]
    assert line.label == "Học vần: dấu thanh" and line.top_mistake["label"] == "nhầm dấu thanh"


# --- endpoints -------------------------------------------------------------------------------------------------------
async def _register(client, name, grade):
    res = await client.post("/api/auth/register",
                            json={"username": name, "email": f"{name}@example.com", "password": PW})
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    await client.patch("/api/auth/me", headers=headers, json={"grade_level": grade})
    uid = (await client.get("/api/auth/me", headers=headers)).json()["id"]
    return headers, uuid.UUID(uid)


async def test_session_carries_say_and_listen(app_client):
    headers, _ = await _register(app_client, "kidph1", 1)
    topics = (await app_client.get("/api/kids/phonics/topics", headers=headers)).json()
    assert len(topics) == 5
    session = (await app_client.post("/api/kids/phonics/start", headers=headers,
                                     json={"topic": "tv_nghe_chon"})).json()
    assert all(it["listen"] and it["say"] for it in session["items"])
    mixed = (await app_client.post("/api/kids/phonics/start", headers=headers, json={})).json()
    assert all(it["say"] for it in mixed["items"])
    answers = [{"id": it["id"], "given": it["answer"]} for it in mixed["items"]]
    result = (await app_client.post("/api/kids/phonics/finish", headers=headers, json={"answers": answers})).json()
    assert result["correct"] == result["total"] and result["star"]

    spelt = (await app_client.post("/api/kids/spelling/start", headers=headers, json={})).json()
    assert all(it["say"] and not it["listen"] for it in spelt["items"])


async def test_phonics_is_for_lop1(app_client):
    headers, _ = await _register(app_client, "kidph2", 3)
    assert (await app_client.get("/api/kids/phonics/topics", headers=headers)).json() == []
    assert (await app_client.post("/api/kids/phonics/start", headers=headers, json={})).status_code == 404
