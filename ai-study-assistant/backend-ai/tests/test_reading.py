"""Đọc hiểu: passages and questions, choosing the next passage, the parent's report and the endpoints."""
import json
import random
import uuid

import pytest
from sqlalchemy import select

import app.core.database as coredb
from app.api.endpoints.kids_vietnamese import _latest_results
from app.api.security.rate_limiter import limiter
from app.kids import reading, skill_report
from app.models.models import SkillAttempt

PW = "firstpassword1"


@pytest.fixture(autouse=True)
def _no_rate_limit(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)


def test_passages_are_well_formed():
    assert {p.grade for p in reading.PASSAGES.values()} == {1, 2, 3, 4, 5}
    for p in reading.PASSAGES.values():
        assert 3 <= len(p.questions) == len(p.evidence)
        assert {q.skill for q in p.questions} & {"tv_read_main", "tv_read_infer"}, p.id
        for q, ev in zip(p.questions, p.evidence):
            assert len(q.id) <= 40 and q.answer == q.options[0]
            assert ev is None or ev in p.text
            if q.skill == "tv_read_detail":
                assert ev, q.text          # a detail question points at its sentence
    assert reading.evidence_for("rd_ga_me:1") == "Gà mẹ xù lông, dang rộng đôi cánh."
    assert reading.evidence_for("rd_ga_me:2") is None and reading.evidence_for("nope:1") is None


def _good_passage(pid="rd_thu"):
    return {"id": pid, "title": "Bài thử", "text": "Con mèo nằm sưởi nắng. Mèo kêu meo meo.", "questions": [
        {"kind": "detail", "ask": "Con mèo làm gì?", "options": ["nằm sưởi nắng", "bắt chuột", "ngủ"],
         "evidence": "Con mèo nằm sưởi nắng."},
        {"kind": "word", "ask": "“Sưởi nắng” là gì?", "options": ["phơi mình cho ấm", "tắm", "chạy"],
         "evidence": None},
        {"kind": "main", "ask": "Bài nói về gì?", "options": ["con mèo", "con chó", "con gà"], "evidence": None},
    ]}


def _write(tmp_path, passages, grade=1, name=None):
    (tmp_path / (name or f"lop{grade}.json")).write_text(
        json.dumps({"grade": grade, "passages": passages}, ensure_ascii=False), encoding="utf-8")
    return tmp_path


def test_load_passages_from_files(tmp_path):
    _write(tmp_path, [_good_passage("rd_b")], grade=2)
    _write(tmp_path, [_good_passage("rd_a")], grade=1)
    loaded = reading.load_passages(tmp_path)
    assert [(p.id, p.grade) for p in loaded] == [("rd_a", 1), ("rd_b", 2)]
    assert [q.id for q in loaded[0].questions] == ["rd_a:0", "rd_a:1", "rd_a:2"]
    assert loaded[0].questions[1].skill == "tv_read_word" and loaded[0].questions[0].answer == "nằm sưởi nắng"


def _broken(**change):
    p = _good_passage()
    q = change.pop("q", None)
    if q is not None:
        p["questions"][0].update(q)
    p.update(change)
    return p


@pytest.mark.parametrize("passage, message", [
    (_broken(id="Bài 1"), "id"),
    (_broken(title=""), "title"),
    (_broken(questions=_good_passage()["questions"][:2]), "at least 3 questions"),
    (_broken(q={"kind": "chi_tiet"}), "kind"),
    (_broken(q={"options": ["nằm sưởi nắng", "ngủ"]}), "options"),
    (_broken(q={"options": ["ngủ", "ngủ", "bắt chuột"]}), "differ"),
    (_broken(q={"evidence": "Con mèo nằm phơi nắng."}), "copied exactly"),
    (_broken(q={"evidence": None}), "needs its evidence"),
    (_broken(questions=[_good_passage()["questions"][0]] * 3), "main or infer"),
])
def test_a_broken_passage_names_file_passage_and_question(tmp_path, passage, message):
    _write(tmp_path, [passage])
    with pytest.raises(reading.PassageError, match=message) as err:
        reading.load_passages(tmp_path)
    assert "lop1.json" in str(err.value)


def test_a_broken_file(tmp_path):
    _write(tmp_path, [_good_passage()])
    _write(tmp_path, [_good_passage()], grade=2)
    with pytest.raises(reading.PassageError, match="already used in lop1.json"):
        reading.load_passages(tmp_path)
    (tmp_path / "lop2.json").write_text("{", encoding="utf-8")
    with pytest.raises(reading.PassageError, match="not valid JSON"):
        reading.load_passages(tmp_path)
    _write(tmp_path, [_good_passage("rd_c")], grade=3, name="lop2.json")
    with pytest.raises(reading.PassageError, match="grade"):
        reading.load_passages(tmp_path)


def test_longer_passages_for_older_grades():
    def avg(g):
        texts = [p.text for p in reading.PASSAGES.values() if p.grade == g]
        return sum(len(t.split()) for t in texts) / len(texts)
    assert avg(1) < avg(2) < avg(3) < avg(4) < avg(5)


def test_choose_own_grade_first_then_lower_then_missed_then_oldest():
    assert reading.choose(3, (), random.Random(1)).grade == 3
    own = [p.id for p in reading.PASSAGES.values() if p.grade == 3]
    history = [("tv_read_detail", f"{pid}:0", True) for pid in own]
    assert reading.choose(3, history, random.Random(1)).grade == 2
    everything = [("tv_read_detail", f"{p.id}:0", True) for p in reading.passages_for_grade(2)]
    # all read: the one read longest ago (last in the newest-first history)
    assert reading.choose(2, everything).id == everything[-1][1].split(":")[0]
    missed = [("tv_read_word", "rd_ga_me:2", False)] + everything
    assert reading.choose(2, [everything[0]] + missed).id == "rd_ga_me"
    assert reading.choose(9).grade == 5


def test_latest_results_counts_only_the_latest_reading():
    history = [  # newest first: latest reading of rd_ga_me 2/3, an older one 0/1, rd_cay_bang 1/1
        ("x", "rd_ga_me:0", True), ("x", "rd_ga_me:1", False), ("x", "rd_ga_me:2", True),
        ("x", "rd_cay_bang:0", True),
        ("x", "rd_ga_me:0", False),
    ]
    assert _latest_results(history) == {"rd_ga_me": [2, 3], "rd_cay_bang": [1, 1]}


def test_report_names_the_reading_skill():
    report = skill_report.build([("tv_read_detail", False, "reading", True, 3)])
    line = report.skills[0]
    assert line.label == "Đọc hiểu: tìm chi tiết" and line.top_mistake["label"] == "bỏ sót chi tiết trong bài"
    assert "chỉ vào câu" in line.top_mistake["tip"]


async def _register(client, name, grade):
    res = await client.post("/api/auth/register",
                            json={"username": name, "email": f"{name}@example.com", "password": PW})
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    await client.patch("/api/auth/me", headers=headers, json={"grade_level": grade})
    uid = (await client.get("/api/auth/me", headers=headers)).json()["id"]
    return headers, uuid.UUID(uid)


async def test_read_a_passage_and_store_the_answers(app_client):
    headers, uid = await _register(app_client, "kidrd1", 2)
    passages = (await app_client.get("/api/kids/reading/passages", headers=headers)).json()
    assert {p["grade"] for p in passages} == {1, 2} and all(p["last_correct"] is None for p in passages)
    assert (await app_client.post("/api/kids/reading/start", headers=headers,
                                  json={"passage": "rd_doi_xanh"})).status_code == 404    # lớp 5

    data = (await app_client.post("/api/kids/reading/start", headers=headers, json={})).json()
    assert data["grade"] == 2 and data["text"] and data["items"]
    assert [it["id"] for it in data["items"]] == [f"{data['id']}:{i}" for i in range(len(data["items"]))]
    first = data["items"][0]
    assert first["evidence"] and first["evidence"] in data["text"]

    wrong = next(o for o in first["options"] if o != first["answer"])
    answers = [{"id": first["id"], "given": wrong}] + [{"id": it["id"], "given": it["answer"]}
                                                       for it in data["items"][1:]]
    result = (await app_client.post("/api/kids/reading/finish", headers=headers, json={"answers": answers})).json()
    assert result["correct"] == len(answers) - 1 and result["missed"][0]["id"] == first["id"]

    async with coredb.async_session() as s:
        attempts = (await s.execute(select(SkillAttempt).where(SkillAttempt.user_id == uid))).scalars().all()
    assert {a.source for a in attempts} == {"reading"} and len(attempts) == len(answers)
    assert next(a for a in attempts if not a.is_correct).error_code == "reading"

    listed = {p["id"]: p for p in (await app_client.get("/api/kids/reading/passages", headers=headers)).json()}
    assert (listed[data["id"]]["last_correct"], listed[data["id"]]["last_total"]) == (len(answers) - 1, len(answers))
    nxt = (await app_client.post("/api/kids/reading/start", headers=headers, json={})).json()
    assert nxt["id"] != data["id"] and nxt["grade"] == 2          # the other lớp 2 passage, still unread
