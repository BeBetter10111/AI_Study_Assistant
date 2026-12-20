"""Tiếng Anh (from lớp 1): the word file, the items built from it, Học từ and Luyện nghe endpoints."""
import json

import pytest

from app.api.security.rate_limiter import limiter
from app.kids import english, grammar, math1, phonics, reading, skill_report, spelling, tv_practice

PW = "firstpassword1"


@pytest.fixture(autouse=True)
def _no_rate_limit(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)


def test_bank_shape():
    assert len(english.TOPICS) >= 8 and all(len(t.items) >= english.MIN_WORDS for t in english.TOPICS.values())
    others = set(phonics.TOPICS) | set(spelling.TOPICS) | set(grammar.TOPICS) | set(reading.TOPICS) | set(math1.TOPICS)
    assert not set(english.TOPICS) & others
    assert {t.code for t in english.BANK.topics_for_grade(1)} == set(english.TOPICS)
    assert {t.code for t in english.BANK.topics_for_grade(3)} == set(english.TOPICS)   # every grade from lớp 1
    for it in english.ITEMS.values():
        assert len(it.id) <= 40 and len(it.options) == 3 == len(set(it.options)) and it.options[0] == it.answer
        assert english.BANK.say_for(it) == it.text                 # the English word, said
        assert english.BANK.listen_for(it.skill)                    # heard, never shown before answering
        word = english._WORD_OF[it.id]
        assert word.word in english.BANK.rule_for_item(it) and english.BANK.meaning_for(it) == word.meaning
        assert "_" not in it.text and "*" not in it.text


def test_wrong_choices_come_from_earlier_words_so_appending_keeps_them():
    for t in english.WORD_TOPICS:
        pictures = [w.picture for w in t.words]
        for i, it in enumerate(english.TOPICS[t.code].items):
            if i >= 3:
                assert set(it.options[1:]) == {pictures[i - 1], pictures[i - 3]}, it.id


def _file(tmp_path, words, code="en_thu"):
    topic = {"code": code, "title": "Thử", "label": "Tiếng Anh: thử", "parent_tip": "Ôn.", "words": words}
    (tmp_path / "lop1.json").write_text(json.dumps({"grade": 1, "topics": [topic]}, ensure_ascii=False),
                                        encoding="utf-8")
    return tmp_path


FOUR = [["cat", "🐱", "con mèo"], ["dog", "🐶", "con chó"], ["fish", "🐟", "con cá"], ["bird", "🐦", "con chim"]]


def test_load_and_broken_files(tmp_path):
    topics, word_topics, _ = english.load(_file(tmp_path, FOUR))
    assert topics[0].items[3].options == ("🐦", "🐟", "🐱") and word_topics[0].words[0].meaning == "con mèo"
    for words, message in [
        (FOUR[:3], "at least"),
        ([*FOUR, ["cat", "🐈", "mèo"]], "already in this topic"),
        ([*FOUR, ["owl", "🐱", "cú"]], "already in this topic"),
        ([*FOUR, ["owl", "🦉"]], r"\[word, picture, meaning\]"),
        ([*FOUR, ["owl ", "🦉", "cú"]], "spaces"),
    ]:
        with pytest.raises(tv_practice.BankFileError, match=message):
            english.load(_file(tmp_path, words))
    with pytest.raises(tv_practice.BankFileError, match="code"):
        english.load(_file(tmp_path, FOUR, code="tv_thu"))


def test_parent_report_labels_english_skills():
    report = skill_report.build([("en_animals", False, "english_word", True, 3), ("en_animals", True, None, True, 1)])
    assert report.skills[0].label == "Tiếng Anh: con vật"


async def _register(client, name, grade):
    res = await client.post("/api/auth/register",
                            json={"username": name, "email": f"{name}@example.com", "password": PW})
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    await client.patch("/api/auth/me", headers=headers, json={"grade_level": grade})
    return headers


async def test_words_and_listening_session(app_client):
    headers = await _register(app_client, "kiden1", 1)
    topics = (await app_client.get("/api/kids/english/words", headers=headers)).json()
    assert {t["code"] for t in topics} == set(english.TOPICS)
    assert topics[0]["words"][0] == {"word": "hello", "picture": "🙋", "meaning": "xin chào"}

    session = (await app_client.post("/api/kids/english/start", headers=headers,
                                     json={"topic": "en_animals"})).json()
    items = session["items"]
    assert all(it["listen"] and it["say"] == it["text"] and it["meaning"] for it in items)
    assert all(it["answer"] in it["options"] and it["text"] in it["rule"] for it in items)
    answers = [{"id": it["id"], "given": it["answer"]} for it in items]
    answers[0]["given"] = next(o for o in items[0]["options"] if o != items[0]["answer"])
    result = (await app_client.post("/api/kids/english/finish", headers=headers, json={"answers": answers})).json()
    assert result["correct"] == len(items) - 1
    assert items[0]["text"] in result["missed"][0]["rule"]       # the missed word with its meaning


async def test_adults_are_refused(app_client):
    res = await app_client.post("/api/auth/register",
                                json={"username": "adulten", "email": "adulten@example.com", "password": PW})
    adult = {"Authorization": f"Bearer {res.json()['access_token']}"}
    assert (await app_client.get("/api/kids/english/words", headers=adult)).status_code == 403
