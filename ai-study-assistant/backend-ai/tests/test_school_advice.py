"""Advice per pupil after a class practice test: the criteria, the model's wording, and who can see it."""
import json

import pytest
from sqlalchemy import select

import app.core.database as coredb
from app.models.models import ClassExamAdvice, ClassExamAttempt
from app.school import advice, jobs, photo
from app.school.curriculum import OUTCOMES
from tests.test_school_api import PW, _login, _pupil, _register
from tests.test_school_photo import ALL_READ, RIGHT, FakeMinio, _hand_in, _setup

GOOD = ("Em làm được một số câu của bài. Thầy/cô nên cho em luyện lại nội dung ưu tiên bằng que tính, "
        "rồi hỏi miệng để xem em đã hiểu chưa.")


def q(no, outcome="T1.SO.04", level="M1", share=0.0, points=1.0, given=1):
    return {"no": no, "outcome": outcome, "level": level, "points": points, "earned": points * share,
            "correct": share == 1, "given": given}


def first(facts):
    return facts["priorities"][0]


# --- criteria --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("right,status", [(4, "support"), (5, "learning"), (7, "learning"), (8, "secure")])
def test_bands_at_50_and_80_percent(right, status):
    facts = advice.build([q(n, share=1.0 if n <= right else 0.0) for n in range(1, 11)])
    lines = facts["priorities"] + facts["strengths"]
    assert [x["status"] for x in lines] == [status]
    assert advice.need(facts) == {"support": 3, "learning": 2, "secure": 0}[status]


def test_the_lowest_level_missed_picks_the_activity():
    m2 = first(advice.build([q(1, level="M1", share=1.0), q(2, level="M2")]))
    assert m2["level"] == "M2" and m2["activity"] == advice.LIBRARY["T1.SO.04"]["activities"]["M2"]
    m1 = first(advice.build([q(1, level="M1"), q(2, level="M2")]))
    assert m1["level"] == "M1" and m1["wrong"] == [1, 2]


def test_at_most_two_priorities_basics_first():
    facts = advice.build([q(1, "T1.SO.09", "M1"), q(2, "T1.SO.09", "M1"), q(3, "T1.SO.02", "M3"), q(4, "T1.SO.02", "M3"),
                          q(5, "T1.SO.01", "M1"), q(6, "T1.SO.01", "M1")])
    assert [x["outcome"] for x in facts["priorities"]] == ["T1.SO.01", "T1.SO.09"] and facts["more"] == 1


def test_one_question_is_not_enough_to_call_an_outcome_weak():
    facts = advice.build([q(1), q(2, "T1.SO.02", share=1.0)])
    assert first(facts)["status"] == "unsure" and "kiểm tra thêm" in advice.render(facts)
    # ... unless an earlier test showed the same
    assert first(advice.build([q(1), q(2, "T1.SO.02", share=1.0)], [q(1)]))["status"] == "support"


def test_blank_answers_are_told_apart_from_wrong_ones():
    right = [q(n, "T1.SO.02", share=1.0) for n in (3, 4, 5)]
    assert first(advice.build([q(1, given=None), q(2, given=[None, None]), *right]))["blank"]
    assert not first(advice.build([q(1), q(2), *right]))["blank"]
    empty = advice.build([q(n, given=None) for n in range(1, 5)])
    assert empty["mostly_blank"] and first(empty)["status"] == "unsure"


def test_progress_is_against_the_pupils_own_earlier_tests():
    now = [q(1, share=1.0), q(2)]
    assert first(advice.build(now, [q(1), q(2)]))["trend"] == "up"
    assert first(advice.build(now, [q(1, share=1.0), q(2, share=1.0)]))["trend"] == "down"
    assert first(advice.build(now, now))["trend"] == "same"
    assert first(advice.build(now, [q(1, "T1.SO.01")]))["trend"] is None


def test_a_secure_pupil_gets_an_extension():
    facts = advice.build([q(1, "T1.SO.02", share=1.0), q(2, share=1.0)])
    assert not facts["priorities"] and facts["extension"]["level"] == "M3" and facts["recheck"] is None


def test_no_questions_at_all():
    assert advice.render(advice.build([]))


def test_library_covers_the_curriculum_without_labels():
    assert set(advice.LIBRARY) == set(OUTCOMES) and len(OUTCOMES) == 29
    for oid, entry in advice.LIBRARY.items():
        assert not advice._BANNED.search(" ".join(entry["activities"].values())), oid
    assert not any(advice._BANNED.search(o.text) for o in OUTCOMES.values())


def test_a_library_that_lacks_an_outcome_is_refused(tmp_path):
    (tmp_path / "lop1.json").write_text('{"outcomes": {}}', encoding="utf-8")
    with pytest.raises(advice.LibraryError):
        advice._load(tmp_path)


# --- the model's text ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("bad", [
    None, "Ngắn quá.", GOOD * 10, GOOD + " Em được 97 điểm.", GOOD + " Em học kém.", GOOD + " 很好", GOOD + " Em chậm hơn.",
    GOOD + " Gia đình cần kèm em.", GOOD + " Em hãy luyện thêm nhé!", GOOD + " Mong em tiến bộ.",
    # written by qwen2.5:7b to the pupil instead of the teacher
    "Em đã làm rất tốt. Ngoài ra, em có thể thử sờ và phân loại các hình bằng bìa để tăng cường nhận dạng hình học.",
    "Đối với hoạt động, em có thể thực hiện phép tính bằng que tính hoặc ngón tay, tập trung vào một loại mỗi lần.", "The pupil did well and should keep practising sums with small objects every day."])
def test_unsafe_or_invented_text_is_refused(bad):
    assert advice.accept(bad, advice.build([q(1), q(2)])) is None


def test_good_text_is_kept():
    facts = advice.build([q(1), q(2)])
    assert advice.accept(f"  {GOOD}\n", facts) == GOOD
    assert advice.accept(GOOD + " Xem câu 1, 2.", facts)
    assert advice.accept("Em cần được hỗ trợ ở phép cộng và phép trừ trong phạm vi 10, xem câu 1 và 2.", facts)
    assert not advice._BANNED.search(advice.render(facts))


_start_job = jobs.submit_advice        # the real one: conftest.app_client replaces it


# --- API -------------------------------------------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def model(monkeypatch, no_rate_limit):
    calls = []

    def llm(prompt, schema, temperature):
        calls.append(prompt)
        return {"nhan_xet": GOOD}
    monkeypatch.setattr(coredb, "minio_client", FakeMinio())
    photo.set_reader(lambda *_: ALL_READ)
    jobs.set_llm_factory(lambda: llm)
    yield calls
    jobs.set_llm_factory(None)
    photo.set_reader(None)


@pytest.fixture
async def w(app_client, monkeypatch):
    """A class with a published test; ``w.asked`` counts the app's requests for the advice job (see ``_write``)."""
    world = await _setup(app_client)
    world.asked = []
    monkeypatch.setattr(jobs, "submit_advice", lambda: world.asked.append(1))
    return world


async def _write():
    """Run the advice job, once the request that asked for it is over."""
    _start_job()
    await jobs.drain()


async def _submit(client, w, answers, pupil=None):
    res = await client.post(f"/api/school/exams/{w.exam}/submit", headers=pupil or w.pupil, json={"answers": answers})
    assert res.status_code == 200, res.text
    if res.json()["first"]:
        assert w.asked
        await _write()
    return res.json()


async def _advice(client, w):
    res = await client.get(f"/api/teacher/exams/{w.exam}/advice", headers=w.teacher)
    assert res.status_code == 200, res.text
    return res.json()


async def test_first_attempt_on_screen_gives_advice_once(app_client, w, model):
    await _submit(app_client, w, {"1": 0, "2": 3, "3": [True, False]})
    got = await _advice(app_client, w)
    [mine] = got["pupils"]
    assert got["missing"] == 0 and mine["score"] == 3 and mine["need"] == 3 and mine["new"]
    assert (mine["text"], mine["source"], mine["status"]) == (GOOD, "ai", "ready")
    assert first(mine)["outcome"] == "T1.SO.09" and first(mine)["wrong"] == [1, 2] and first(mine)["activity"]
    assert len(model) == 1 and w.student["name"] not in model[0]            # no name goes to the model

    await _submit(app_client, w, RIGHT)                                      # doing it again changes nothing
    assert (await _advice(app_client, w))["pupils"][0]["score"] == 3 and len(model) == 1

    async def new():
        return (await app_client.get("/api/teacher/exams", headers=w.teacher)).json()[0]["advice_new"]
    assert await new() == 1
    await app_client.post(f"/api/teacher/exams/{w.exam}/advice/seen", headers=w.teacher)
    assert await new() == 0 and not (await _advice(app_client, w))["pupils"][0]["new"]


async def test_a_confirmed_paper_gives_advice(app_client, w):
    row = await _hand_in(app_client, w)
    assert (await _advice(app_client, w))["pupils"] == []                    # not before the teacher confirms
    res = await app_client.post(f"/api/teacher/exams/{w.exam}/papers/{row['id']}/confirm", headers=w.teacher,
                                json={"answers": {**RIGHT, "1": 0}})
    assert res.status_code == 200, res.text
    assert w.asked == [1]
    await _write()
    [mine] = (await _advice(app_client, w))["pupils"]
    assert mine["source"] == "ai" and mine["priorities"]


@pytest.mark.parametrize("reply", [RuntimeError("model down"), {"nhan_xet": "Em học kém."}, {}])
async def test_the_rule_based_text_stays_when_the_model_fails(app_client, w, reply):
    def llm(prompt, schema, temperature):
        if isinstance(reply, Exception):
            raise reply
        return reply
    jobs.set_llm_factory(lambda: llm)
    await _submit(app_client, w, {})
    [mine] = (await _advice(app_client, w))["pupils"]
    assert mine["source"] == "rules" and mine["status"] == "ready" and "bỏ trống" in mine["text"]


async def test_a_failure_in_the_advice_never_loses_the_score(app_client, w, monkeypatch):
    def broken(*_):
        raise ValueError("bug")
    with monkeypatch.context() as m:
        m.setattr(advice, "build", broken)
        assert (await _submit(app_client, w, RIGHT))["score"] == 10
    assert (await _advice(app_client, w)) == {"pupils": [], "missing": 1}
    res = await app_client.post(f"/api/teacher/exams/{w.exam}/advice/generate", headers=w.teacher)
    assert res.json() == {"added": 1}
    await _write()
    got = await _advice(app_client, w)
    assert got["missing"] == 0 and got["pupils"][0]["extension"]


async def test_a_duplicate_first_attempt_keeps_both_scores(app_client, w):
    """Two hand-ins at once can both look like the first: the second advice is refused, not the attempt."""
    from app.school.attempts import add_advice
    await _submit(app_client, w, {})
    async with coredb.async_session() as s:
        old = (await s.execute(select(ClassExamAttempt))).scalar_one()
        twin = ClassExamAttempt(exam_id=old.exam_id, student_id=old.student_id, per_item_json=old.per_item_json)
        s.add(twin)
        assert not await add_advice(s, twin)
        await s.commit()
    async with coredb.async_session() as s:
        assert len((await s.execute(select(ClassExamAttempt))).scalars().all()) == 2
        assert len((await s.execute(select(ClassExamAdvice))).scalars().all()) == 1


async def test_waiting_advice_is_written_after_a_restart(app_client, w):
    res = await app_client.post(f"/api/school/exams/{w.exam}/submit", headers=w.pupil, json={"answers": {}})
    assert res.status_code == 200                                            # the server stops before the job runs
    [mine] = (await _advice(app_client, w))["pupils"]
    assert mine["status"] == "pending" and mine["text"]                      # readable already
    w.asked.clear()
    async with coredb.async_session() as s:
        await jobs.recover_interrupted(s)
    assert w.asked == [1]
    await _write()
    assert (await _advice(app_client, w))["pupils"][0]["status"] == "ready"


async def test_every_pupil_of_the_class_is_written_and_listed_by_need(app_client, w, model):
    other, _ = await _pupil(app_client, w.cls, 1)
    await _submit(app_client, w, RIGHT)
    await _submit(app_client, w, {"1": 0, "2": 1, "3": [False, True]}, other)
    got = (await _advice(app_client, w))["pupils"]
    assert [p["need"] for p in got] == [3, 0] and len(model) == 2


async def test_only_the_class_teacher_sees_advice(app_client, w):
    await _submit(app_client, w, {})
    url = f"/api/teacher/exams/{w.exam}/advice"
    parent = await _register(app_client, "parent")
    for headers in (w.pupil, parent, w.admin):
        assert (await app_client.get(url, headers=headers)).status_code == 403
    t2 = (await app_client.post("/api/admin/school/teachers", headers=w.admin, json={
        "email": "thay.binh@example.com", "full_name": "Trần Bình", "password": PW})).json()
    await app_client.post("/api/admin/school/classes", headers=w.admin,
                          json={"name": "1B", "grade": 1, "teacher_id": t2["id"]})
    stranger = await _login(app_client, "thay.binh@example.com")
    assert (await app_client.get(url, headers=stranger)).status_code == 404
    for action in ("seen", "generate"):
        assert (await app_client.post(f"{url}/{action}", headers=stranger)).status_code == 404
    assert "advice" not in json.dumps((await app_client.get("/api/school/exams", headers=w.pupil)).json())
