"""End-to-end flow over HTTP: view problem -> submit -> worker judges (real code execution) -> result, hints, rewards, admin."""
import json

from app.config import settings
from tests.practice_fixtures import load_spec

WRONG_ALL_NEGATIVE = (  # forgets that the subarray must be non-empty => prints 0 when every value is negative
    "n = int(input())\na = list(map(int, input().split()))\nbest = cur = 0\n"
    "for x in a:\n    cur = max(0, cur + x)\n    best = max(best, cur)\nprint(best)\n"
)
CORRECT = load_spec("doan-con-tong-lon-nhat")["reference_solution"]
QUADRATIC = (
    "n = int(input())\na = list(map(int, input().split()))\nbest = a[0]\n"
    "for i in range(n):\n    s = 0\n    for j in range(i, n):\n        s += a[j]\n        best = max(best, s)\n"
    "print(best)\n"
)


def _sse_events(text: str):
    return [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:")]


async def _submit(p, headers, code, slug="doan-con-tong-lon-nhat"):
    res = await p.client.post(f"/api/practice/problems/{slug}/submissions", headers=headers, json={"code": code})
    assert res.status_code == 202, res.text
    sid = res.json()["submission_id"]
    p.run_worker()
    return (await p.client.get(f"/api/practice/submissions/{sid}", headers=headers)).json()


async def test_requires_login(practice):
    assert (await practice.client.get("/api/practice/problems")).status_code == 401


async def test_problem_list_and_detail_hide_hidden_tests_and_drafts(practice):
    practice.seed("doan-con-tong-lon-nhat")
    practice.seed("tong-hai-so", status="draft")
    headers = await practice.register("anna")

    items = (await practice.client.get("/api/practice/problems", headers=headers)).json()
    assert [i["slug"] for i in items] == ["doan-con-tong-lon-nhat"]
    assert items[0]["my_status"] == "new"

    detail = (await practice.client.get("/api/practice/problems/doan-con-tong-lon-nhat", headers=headers)).json()
    assert len(detail["samples"]) == 1 and detail["samples"][0]["output"].strip() == "6"
    assert "reference_solution" not in detail
    assert detail["level"] == "easy"  # every learner starts at the first RL level
    assert (await practice.client.get("/api/practice/problems/tong-hai-so", headers=headers)).status_code == 404


async def test_wrong_answer_then_hints_then_accepted(practice, monkeypatch):
    monkeypatch.setattr(settings, "practice_llm_hints", False)  # deterministic template hints
    # The counterexample search is randomised (seeded by the submission id); a large budget makes missing the
    # all-negative counterexample practically impossible (~1e-5) so this test is not flaky.
    monkeypatch.setattr(settings, "practice_counterexample_runs", 80)
    practice.seed("doan-con-tong-lon-nhat")
    headers = await practice.register("binh")

    wrong = await _submit(practice, headers, WRONG_ALL_NEGATIVE)
    assert wrong["verdict"] == "WA" and wrong["status"] == "done"
    assert 0 < wrong["passed"] < wrong["total"]
    assert wrong["diagnosis"]["category"] in ("edge_case", "logic_hidden")
    assert "counterexample" not in wrong["diagnosis"]  # level 3 hint only
    sample = next(t for t in wrong["tests"] if t["is_sample"])
    assert sample["verdict"] == "AC" and "input" in sample
    hidden = [t for t in wrong["tests"] if not t["is_sample"]]
    assert all("input" not in t and "expected" not in t for t in hidden)
    assert wrong["next_hint_level"] == 1

    url = f"/api/practice/submissions/{wrong['id']}/hints"
    assert (await practice.client.post(url, headers=headers, json={"level": 2})).status_code == 409  # in order

    events = _sse_events((await practice.client.post(url, headers=headers, json={"level": 1})).text)
    assert [e["type"] for e in events][-1] == "result"
    assert events[-1]["data"]["source"] == "template"

    events = _sse_events((await practice.client.post(url, headers=headers, json={"level": 2})).text)
    level3 = _sse_events((await practice.client.post(url, headers=headers, json={"level": 3})).text)[-1]["data"]
    assert "Smallest counterexample" in level3["content"]
    # The counterexample is the smallest generated input where the bug shows: all values negative.
    block = level3["content"].split("Input:\n```\n")[1].split("```")[0]
    values = [int(x) for x in block.split()[1:]]
    assert values and all(v < 0 for v in values)

    # Requesting the same level again returns the stored hint (no new LLM call, no extra penalty).
    again = _sse_events((await practice.client.post(url, headers=headers, json={"level": 3})).text)
    assert again[-1]["data"]["content"] == level3["content"]

    ok = await _submit(practice, headers, CORRECT)
    assert ok["verdict"] == "AC" and ok["passed"] == ok["total"]
    assert ok["reward"]["first_solve"] is True
    assert ok["reward"]["hints_used"] == 3
    # RL: solved a medium problem (above the starting level) but with 1 wrong try + all 3 hints -> no promotion.
    assert ok["reward"]["level"]["signal"] == "solved" and ok["reward"]["level"]["changed"] is False
    assert ok["next_hint_level"] is None

    stats = (await practice.client.get("/api/practice/me/stats", headers=headers)).json()
    assert "coins" not in stats and stats["solved"]["medium"] == 1 and stats["level"]["level"] == "easy"
    assert stats["streak"]["current"] == 1 and stats["streak"]["today_done"] is True
    assert {b["code"] for b in stats["badges"]} >= {"first_solve"}

    # Re-solving earns nothing.
    again_ok = await _submit(practice, headers, CORRECT)
    assert again_ok["reward"]["first_solve"] is False and again_ok["reward"]["level"] is None
    assert (await practice.client.get("/api/practice/me/coins", headers=headers)).status_code == 404
    assert practice.published[-1]["verdict"] == "AC"


async def test_clean_first_try_promotes_level_and_recommends_next(practice):
    practice.seed("tong-hai-so")
    practice.seed("doan-con-tong-lon-nhat")
    headers = await practice.register("chiara")
    code = load_spec("tong-hai-so")["reference_solution"]
    res = await _submit(practice, headers, code, slug="tong-hai-so")
    assert res["verdict"] == "AC"
    assert res["reward"]["level"] == {"signal": "solved", "reward": 1.0, "before": "easy", "after": "medium",
                                      "changed": True}
    level = (await practice.client.get("/api/practice/me/level", headers=headers)).json()
    assert level["level"] == "medium" and level["label"] == "Intermediate"
    assert level["recommended"]["slug"] == "doan-con-tong-lon-nhat"  # the only unsolved one, at the new level
    assert level["recommended"]["reason"] == "at_level"


async def test_tle_and_compile_error_and_runtime_error(practice):
    practice.seed("doan-con-tong-lon-nhat")
    headers = await practice.register("dung")
    tle = await _submit(practice, headers, QUADRATIC)
    assert tle["verdict"] == "TLE"
    assert tle["diagnosis"]["category"] == "complexity"
    assert tle["diagnosis"]["failed_tags"].get("large", 0) >= 1

    ce = await _submit(practice, headers, "print(")
    assert ce["verdict"] == "CE" and ce["compile_line"] == 1

    re_ = await _submit(practice, headers, "a = []\nprint(a[0])")
    assert re_["verdict"] == "RE"


async def test_pending_limit_and_validation(practice):
    practice.seed("tong-hai-so")
    headers = await practice.register("emma")
    url = "/api/practice/problems/tong-hai-so/submissions"
    for _ in range(settings.practice_max_pending_submissions):
        assert (await practice.client.post(url, headers=headers, json={"code": "print(1)"})).status_code == 202
    assert (await practice.client.post(url, headers=headers, json={"code": "print(1)"})).status_code == 429
    assert (await practice.client.post(url, headers=headers, json={"code": "   "})).status_code == 400
    big = "x = 1\n" * 20000
    practice.enqueued.clear()
    assert (await practice.client.post(url, headers=headers, json={"code": big})).status_code in (413, 429)


async def test_submissions_are_private(practice):
    practice.seed("tong-hai-so")
    alice = await practice.register("alice")
    bob = await practice.register("bobby")
    res = await practice.client.post("/api/practice/problems/tong-hai-so/submissions", headers=alice,
                                     json={"code": "print(1)"})
    sid = res.json()["submission_id"]
    assert (await practice.client.get(f"/api/practice/submissions/{sid}", headers=bob)).status_code == 404
    assert (await practice.client.post(f"/api/practice/submissions/{sid}/hints", headers=bob,
                                       json={"level": 1})).status_code == 404


async def test_badge_catalog(practice):
    headers = await practice.register("giang")
    catalog = (await practice.client.get("/api/practice/badges", headers=headers)).json()
    assert any(b["code"] == "streak_7" for b in catalog)
    assert not any(b["earned"] for b in catalog)


async def test_admin_endpoints_require_admin_and_draft_flow(practice):
    member = await practice.register("member")
    admin = await practice.register("boss", admin=True)
    assert (await practice.client.get("/api/practice/admin/problems", headers=member)).status_code == 403

    spec = load_spec("chuoi-doi-xung")
    res = await practice.client.post("/api/practice/admin/problems/import", headers=admin, json=spec)
    assert res.status_code == 201, res.text
    problem_id = res.json()["id"]
    assert res.json()["tests"] >= 8

    bad = dict(spec, slug="sai-dap-an", tests=[dict(spec["tests"][0], expected="NO\n")] + spec["tests"][1:])
    res = await practice.client.post("/api/practice/admin/problems/import", headers=admin, json=bad)
    assert res.status_code == 422 and "differs" in res.json()["detail"]

    drafts = (await practice.client.get("/api/practice/admin/problems?status=draft", headers=admin)).json()
    assert [d["slug"] for d in drafts] == ["chuoi-doi-xung"]
    full = (await practice.client.get(f"/api/practice/admin/problems/{problem_id}", headers=admin)).json()
    assert full["reference_solution"] and full["tests"][0]["is_sample"]

    # Admin can test a draft, but it never earns rewards.
    draft_try = await _submit(practice, admin, spec["reference_solution"], slug="chuoi-doi-xung")
    assert draft_try["verdict"] == "AC" and draft_try["reward"]["blocked"] == "unpublished"
    assert draft_try["reward"]["level"] is None  # testing a draft never moves the admin's own level

    res = await practice.client.patch(f"/api/practice/admin/problems/{problem_id}", headers=admin,
                                      json={"status": "published", "difficulty": "medium", "title": "Đối xứng"})
    assert res.status_code == 200
    items = (await practice.client.get("/api/practice/problems", headers=member)).json()
    assert items[0]["title"] == "Đối xứng" and items[0]["difficulty"] == "medium"


async def test_websocket_rejects_missing_token(practice):
    from starlette.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect

    import app.main as m

    client = TestClient(m.app)  # no `with`: do not run the app lifespan (warm-up, migrations)
    with client.websocket_connect("/api/practice/ws") as ws:
        ws.send_json({"token": "not-a-jwt"})
        try:
            ws.receive_json()
            closed = False
        except WebSocketDisconnect as exc:
            closed = exc.code == 4401
    assert closed


async def test_hint_cites_the_learners_own_course_material(practice, monkeypatch):
    """RAG x practice: a level-1 hint quotes the learner's uploaded document when it is relevant enough."""
    from sqlalchemy.orm import Session

    from app.models.models import Document, User
    from app.rag.vector_store import vector_store

    monkeypatch.setattr(settings, "practice_llm_hints", False)
    practice.seed("doan-con-tong-lon-nhat")
    headers = await practice.register("hana")
    with Session(practice.sync_engine) as session:
        user = session.query(User).filter_by(username="hana").one()
        doc = Document(owner_id=user.id, filename="CTDL-bai-giang-3.pdf", status="embedded")
        session.add(doc)
        session.commit()
        doc_id, owner_id = str(doc.id), str(user.id)

    seen = {}

    def fake_search(query, limit, owner_id=None, **kw):
        seen.update(query=query, owner_id=owner_id)
        return [
            {"content": "Bài toán đoạn con có tổng lớn nhất: khởi tạo bằng phần tử đầu tiên, không phải 0, "
                        "vì đoạn con phải khác rỗng.", "document_id": doc_id, "page_number": 12,
             "vector_score": 0.71},
            {"content": "Lịch sử môn học", "document_id": doc_id, "page_number": 1, "vector_score": 0.20},
        ]

    monkeypatch.setattr(vector_store, "search_similar_chunks", fake_search)
    wrong = await _submit(practice, headers, WRONG_ALL_NEGATIVE)
    events = _sse_events((await practice.client.post(f"/api/practice/submissions/{wrong['id']}/hints",
                                                     headers=headers, json={"level": 1})).text)
    steps = {e["id"]: e for e in events if e["type"] == "step" and e["status"] == "done"}
    assert steps["material"]["detail"] == "1 relevant passages"
    content = events[-1]["data"]["content"]
    assert "Review in your documents" in content and "CTDL-bai-giang-3.pdf, page 12" in content
    assert "Lịch sử môn học" not in content  # below the similarity threshold
    assert seen["owner_id"] == owner_id    # only the learner's own documents are searched
    assert "arrays" in seen["query"]         # topics of the problem are part of the query

    # Level 3 is the counterexample: no material search there.
    for lvl in (2, 3):
        events = _sse_events((await practice.client.post(f"/api/practice/submissions/{wrong['id']}/hints",
                                                         headers=headers, json={"level": lvl})).text)
    assert not any(e.get("id") == "material" for e in events)
