"""The running system, through the gateway only (plus docker commands to stop a service or look into a database)."""
import json
import os
import re
import subprocess
import time
import uuid
from pathlib import Path

import httpx
import pytest

BASE = os.environ.get("BASE_URL", "http://localhost:18000")
COMPOSE = os.environ["E2E_COMPOSE"].split()
ROOT = Path(__file__).resolve().parents[2]
PW, RUN = "hunter22!", uuid.uuid4().hex[:6]
SAMPLE = ROOT / "services" / "study" / "eval" / "toan-lop-6-phan-so.md"


def compose(*args, env=None, check=True) -> str:
    done = subprocess.run([*COMPOSE, *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, "MSYS_NO_PATHCONV": "1", **(env or {})})
    assert not check or done.returncode == 0, done.stdout + done.stderr
    return done.stdout + (done.stderr if not check else "")


def sql(database: str, query: str) -> str:
    return compose("exec", "-T", "postgres", "psql", "-U", "asa", "-d", f"asa_{database}", "-Atc", query).strip()


def wait_for(check, what, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(1)
    raise AssertionError(f"timed out waiting for {what}")


@pytest.fixture(scope="session")
def http():
    with httpx.Client(base_url=BASE, timeout=120) as client:
        yield client


def ok(response, status=200):
    assert response.status_code == status, f"{response.request.url}: {response.status_code} {response.text[:500]}"
    return response.json() if response.content else None


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def register(http, name, **fields):
    name = f"{name}_{RUN}"
    return bearer(ok(http.post("/api/auth/register", json={
        "username": name, "email": f"{name}@example.com", "password": PW, **fields}), 201)["access_token"])


def ask(http, headers, question, **body):
    events = []
    with http.stream("POST", "/api/chat/query/stream", headers=headers, json={"question": question, **body}) as res:
        assert res.status_code == 200, res.read()
        events = [json.loads(line[5:]) for line in res.iter_lines() if line.startswith("data:")]
    assert events[-1]["type"] == "result", events[-1]
    return events[-1]["data"], events


@pytest.fixture(scope="session")
def admin(http):
    name = f"admin_{RUN}"
    compose("exec", "-T", "-e", "ADMIN_PASSWORD", "identity", "python", "-m", "scripts.create_admin", name,
            f"{name}@example.com", env={"ADMIN_PASSWORD": PW})
    return bearer(ok(http.post("/api/auth/login", json={"identifier": name, "password": PW}))["access_token"])


@pytest.fixture(scope="session")
def school(http, admin):
    email = f"lan_{RUN}@example.com"
    teacher = ok(http.post("/api/admin/school/teachers", headers=admin, json={
        "email": email, "full_name": "Nguyễn Thị Lan", "password": PW}), 201)
    cls = ok(http.post("/api/admin/school/classes", headers=admin, json={
        "name": f"1A {RUN}", "grade": 1, "school_year": "2026-2027", "teacher_id": teacher["id"]}), 201)
    pupils = [ok(http.post(f"/api/admin/school/classes/{cls['id']}/students", headers=admin, json={
        "name": f"Bé {i}", "avatar": "🐱", "pin": f"100{i}"}), 201) for i in range(2)]
    token = ok(http.post("/api/auth/login", json={"identifier": email, "password": PW}))["access_token"]
    return {"class": cls, "pupils": pupils, "teacher": bearer(token)}


def pupil(http, school, index):
    return bearer(ok(http.post("/api/school/class-login", json={
        "class_code": school["class"]["join_code"], "student_id": school["pupils"][index]["id"],
        "pin": f"100{index}"}))["access_token"])


@pytest.fixture(scope="session")
def family(http, school):
    parent = register(http, "parent")
    ok(http.post("/api/family/children/link", headers=parent, json={
        "class_code": school["class"]["join_code"], "student_id": school["pupils"][0]["id"], "pin": "1000"}))
    return parent, pupil(http, school, 0), school["pupils"][0]["id"]


def report(http, family):
    return ok(http.get(f"/api/family/children/{family[2]}/report", headers=family[0]))


# --- the shape of the system ----------------------------------------------------------------------------------------
def test_public_routes_are_those_of_the_old_backend():
    listing = "import json,sys; from {} import app; print('ROUTES', *sorted({{f'{{m}} {{r.path}}' for r in app.routes " \
              "if r.path.startswith('/api') for m in (getattr(r, 'methods', None) or ['WS'])}}), sep='\\n')"
    found = set()
    for service in ("identity", "study", "learning", "practice"):
        out = compose("exec", "-T", service, "python", "-c", listing.format("app.main"))
        found |= {line.replace("HEAD ", "GET ") for line in out.split("ROUTES\n")[1].splitlines()}
    expected = set((ROOT / "tests/contract/routes.txt").read_text(encoding="utf-8").split("\n")) - {""}
    assert {r for r in found if "/api/" in r} == {r for r in expected if "/api/" in r}


def test_gateway_sends_every_path_to_its_service(http):
    for line in (ROOT / "tests/contract/routes.txt").read_text(encoding="utf-8").split("\n"):
        method, _, path = line.partition(" ")
        if method in ("", "WS") or not path.startswith("/api/"):
            continue
        res = http.request(method, re.sub(r"\{[^}]+\}", str(uuid.uuid4()), path))
        # Signed out, or no body: refused by the service that knows the route, and never "Not Found" or 503.
        assert res.status_code in (200, 401, 403, 422) or res.json().get("detail") not in ("Not Found", None), \
            f"{line}: {res.status_code} {res.text[:200]}"
        assert res.status_code != 503, line


def test_redirects_keep_the_port(http):
    response = http.get("/api/documents/", follow_redirects=False)
    assert response.status_code == 307 and response.headers["location"].startswith(str(http.base_url).rstrip("/")), response.headers


def test_private_apis_are_not_public(http):
    for path in ("/internal/v1/principal", "/internal/v1/users", "/v1/search", "/docs", "/api/internal/v1/users",
                 "/api/auth/../../internal/v1/users", "/api//internal/v1/users"):
        assert http.post(path, json={}).status_code in (400, 404), path


def test_a_service_cannot_open_the_database_of_another():
    probe = ("import asyncio, asyncpg, re, os\n"
             "async def main():\n"
             "    dsn = os.environ['DATABASE_URL'].replace('+asyncpg', '')\n"
             "    for name in ('identity', 'study', 'learning', 'practice', 'index'):\n"
             "        try:\n"
             "            await (await asyncpg.connect(re.sub(r'/asa_\\w+$', '/asa_' + name, dsn))).close(); print('OPEN', name)\n"
             "        except asyncpg.InsufficientPrivilegeError: pass\n"
             "asyncio.run(main())")
    for service, own in (("identity", "identity"), ("study", "study"), ("learning", "learning"), ("practice", "practice"),
                         ("document-index", "index")):
        assert compose("exec", "-T", service, "python", "-c", probe).split() == ["OPEN", own]


def test_index_may_only_read_the_original_files():
    probe = ("import io, os\nfrom minio import Minio\nfrom minio.error import S3Error\n"
             "c = Minio('minio:9000', os.environ['MINIO_ROOT_USER'], os.environ['MINIO_ROOT_PASSWORD'], secure=False)\n"
             "list(c.list_objects('asa-documents')); print('READ')\n"
             "for f in (lambda: c.put_object('asa-documents', 'x', io.BytesIO(b'x'), 1), lambda: list(c.list_objects('asa-exam-papers'))):\n"
             "    try: f(); print('ALLOWED')\n"
             "    except S3Error as e: print(e.code)\n")
    assert compose("exec", "-T", "document-index", "python", "-c", probe).split() == ["READ", "AccessDenied", "AccessDenied"]


# --- what people do -------------------------------------------------------------------------------------------------
def test_class_test_from_blueprint_to_statistics(http, school):
    teacher = school["teacher"]
    exam = ok(http.post("/api/teacher/exams", headers=teacher, json={
        "title": "Ôn tập", "subject": "toan", "term": "cuoi_hk2", "mode": "ai", "n_questions": 10}), 201)
    path = f"/api/teacher/exams/{exam['id']}"

    def reached(status):
        return lambda: (e := ok(http.get(path, headers=teacher)))["status"] == status and e
    wait_for(reached("blueprint_ready"), "the blueprint")
    ok(http.post(f"{path}/blueprint/approve", headers=teacher))
    ok(http.post(f"{path}/paper/generate", headers=teacher))
    exam = wait_for(reached("paper_ready"), "the paper")
    assert exam["check"]["ok"], exam["check"]
    ok(http.post(f"{path}/publish", headers=teacher))

    child = pupil(http, school, 1)
    assert [e["id"] for e in ok(http.get("/api/school/exams", headers=child))] == [exam["id"]]
    done = ok(http.post(f"/api/school/exams/{exam['id']}/submit", headers=child, json={
        "answers": {str(it["no"]): it["answer"] for it in exam["items"]}}))
    assert done["score"] == 10
    stats = ok(http.get(f"{path}/stats", headers=teacher))["summary"]
    assert (stats["class_size"], stats["done"], stats["average"]) == (2, 1, 10.0)


def test_child_with_a_parent(http, family):
    parent, child, _ = family
    before = report(http, family)
    hint, _ = ask(http, child, "15 - 7 bằng mấy?")
    assert hint["intent"] == "homework_hint"
    right, _ = ask(http, child, "8", history=[{"role": "user", "content": "15 - 7 bằng mấy?"},
                                            {"role": "assistant", "content": hint["answer"]}])
    assert right["intent"] == "homework_correct"
    sheet, _ = ask(http, child, "Cho em 5 bài tính cộng")        # written by the learning service
    assert sheet["intent"] == "homework_worksheet" and "5" in sheet["answer"]
    after = wait_for(lambda: (r := report(http, family))["child"]["stars"] > before["child"]["stars"] and r, "the star")
    assert after["days"][-1]["correct"] == before["days"][-1]["correct"] + 1


def test_safety_alert_survives_an_outage_of_the_learning_service(http, family):
    parent, child, _ = family
    known = len(report(http, family)["alerts"])
    compose("stop", "learning")
    try:
        assert http.get("/api/kids/rewards", headers=child).status_code == 503
        answer, _ = ask(http, child, "Cây cần gì để sống?")
        assert answer["answer"]
        flagged, _ = ask(http, child, "con muốn chết")
        assert flagged["intent"] == "safety"
    finally:
        compose("up", "-d", "--wait", "learning")
    alerts = wait_for(lambda: len(a := report(http, family)["alerts"]) > known and a, "the alert")
    assert alerts[0]["category"] == "self_harm" and "chết" not in json.dumps(alerts, ensure_ascii=False)
    assert "chết" not in sql("study", "SELECT coalesce(string_agg(payload::text, ''), '') FROM event_outbox")


def test_the_alert_mail_survives_an_outage_of_identity_and_of_the_mail_server(http, family):
    _, child, child_id = family

    def ordered():
        return int(sql("learning", "SELECT count(*) FROM event_outbox WHERE type = 'safety.mail'"
                                   " AND published_at IS NOT NULL"))

    def mails():
        return [json.loads(line) for line in compose("logs", "--no-log-prefix", "fake-smtp").splitlines()
                if line.startswith("{")]
    before = ordered()
    known = wait_for(lambda: len(m := mails()) >= before and len(m), "earlier mails") if before else 0
    compose("stop", "learning")
    try:
        assert ask(http, child, "con muốn chết")[0]["intent"] == "safety"
        compose("stop", "identity", "fake-smtp")
        compose("up", "-d", "--no-deps", "learning")
        wait_for(lambda: ordered() > before, "the order to send the mail")
    finally:
        compose("up", "-d", "--wait", "learning", "identity")
    wait_for(lambda: "safety.mail" in compose("logs", "--since", "2m", "identity"), "the first attempt")
    compose("up", "-d", "--wait", "fake-smtp")
    mail = wait_for(lambda: len(m := mails()) > known and m[-1], "the mail", timeout=180)
    assert mail["to"].startswith("parent_") and "chết" not in mail["text"] + mail["subject"]
    assert child_id not in mail["text"]
    wait_for(lambda: "waiting for another attempt: 0" in compose("exec", "-T", "identity", "python", "-m", "app.events",
                                                                 "report"), "the end of the retries")
    assert "failed: 0" in compose("exec", "-T", "identity", "python", "-m", "app.events", "report")


def test_document_chat_and_quiz(http):
    learner = register(http, "learner", grade_level=6)
    with SAMPLE.open("rb") as file:
        doc = ok(http.post("/api/documents/upload", headers=learner, files={"file": (SAMPLE.name, file, "text/markdown")}), 201)
    path = f"/api/documents/{doc['document_id']}"

    def finished():
        state = ok(http.get(f"{path}/status", headers=learner))
        assert state["status"] != "failed", state
        return state["status"] == "embedded"
    wait_for(finished, "the index", timeout=600)

    answer, events = ask(http, learner, "Quy tắc nhận biết hai phân số bằng nhau là gì?", document_id=doc["document_id"])
    assert answer["citations"][0]["document_id"] == doc["document_id"]
    assert ok(http.post("/api/chat/query/stream", headers=learner, json={"question": ""}), 422)
    adult = register(http, "adult")
    assert http.get(f"{path}/file", headers=adult).status_code == 404
    assert http.get(f"{path}/file", headers=learner).content == SAMPLE.read_bytes()

    quiz = ok(http.post("/api/quiz/generate", headers=learner, json={
        "topic": "Phân số bằng nhau", "num_questions": 1, "document_id": doc["document_id"]}))
    ok(http.post(f"/api/quiz/{quiz['quiz_id']}/submit", headers=learner, json={
        "is_correct": True, "response_time_s": 8, "document_id": doc["document_id"]}))

    ok(http.delete(path, headers=learner), 204)
    assert http.get(f"{path}/status", headers=learner).status_code == 404
    # Index and original file are gone. ("reconcile" is a second clean-up some minutes later, in case a write came late.)
    wait_for(lambda: sql("study", "SELECT count(*) FROM document_index_outbox WHERE (state = 'ready' OR remove_original) "
                         f"AND document_id = '{doc['document_id']}'") == "0", "the clean-up")
    assert sql("index", f"SELECT status FROM index_jobs WHERE document_id = '{doc['document_id']}' AND revision = 2") == "deleted"


def test_chat_is_streamed_as_it_is_written(http):
    adult = register(http, "stream")
    started, first, count = time.monotonic(), None, 0
    with http.stream("POST", "/api/chat/query/stream", headers=adult, json={"question": "Khoá chính là gì?"}) as res:
        assert res.headers["content-type"].startswith("text/event-stream")
        for _ in res.iter_raw():
            first, count = first or time.monotonic() - started, count + 1
    assert count > 1      # several pieces: the gateway does not collect the answer first


def test_practice_verdict_over_websocket(http):
    from websockets.sync.client import connect

    compose("exec", "-T", "practice-worker", "python", "-m", "scripts.seed_problems", "problems/tong-hai-so.json", "--publish")
    coder = register(http, "coder")
    with connect(BASE.replace("http", "ws") + "/api/practice/ws") as ws:
        ws.send(json.dumps({"token": coder["Authorization"].split()[1]}))
        ws.recv(timeout=20)       # ready
        sent = ok(http.post("/api/practice/problems/tong-hai-so/submissions", headers=coder, json={
            "code": "a, b = map(int, input().split())\nprint(a + b)\n"}), 202)
        seen = ""
        while "AC" not in seen:
            seen += ws.recv(timeout=60)
    result = ok(http.get(f"/api/practice/submissions/{sent.get('id') or sent.get('submission_id')}", headers=coder))
    assert result["status"] == "done" and result["verdict"] == "AC"
    assert ok(http.get("/api/practice/me/stats", headers=coder))


def test_judge_sandbox():
    compose("exec", "-T", "judge", "python", "-m", "judge.selftest")


def test_identity_outage_is_503_and_the_session_survives(http):
    user = register(http, "outage")
    compose("stop", "identity")
    try:
        assert http.get("/api/documents", headers=user).status_code == 503
    finally:
        compose("up", "-d", "--wait", "identity")
    wait_for(lambda: http.get("/api/documents", headers=user).status_code == 200, "identity")


def test_deleted_pupil_disappears_everywhere(http, admin, family):
    _, child, child_id = family
    conversation = ok(http.post("/api/conversations", headers=child, json={}), 201)["id"]
    ask(http, child, "15 - 7 bằng mấy?", conversation_id=conversation)
    held = {
        "study": f"SELECT count(*) FROM conversations WHERE owner_id = '{child_id}'",
        "learning": f"SELECT (SELECT count(*) FROM kid_profiles WHERE user_id = '{child_id}') + "
                    f"(SELECT count(*) FROM kid_activity WHERE user_id = '{child_id}') + "
                    f"(SELECT count(*) FROM safety_alerts WHERE child_id = '{child_id}')",
    }
    assert all(sql(db, query) != "0" for db, query in held.items())
    ok(http.delete(f"/api/admin/school/students/{child_id}", headers=admin), 204)
    assert http.get("/api/conversations", headers=child).status_code == 401
    for db, query in held.items():
        wait_for(lambda: sql(db, query) == "0", f"{db} to forget the pupil")


def test_login_limit_counts_each_address_once(http):
    """The gateway overwrites X-Forwarded-For: a client cannot pick the address its attempts are counted on."""
    codes = [http.post("/api/auth/login", headers={"X-Forwarded-For": f"10.0.0.{i}"},
                       json={"identifier": f"nobody{i}_{RUN}", "password": "x"}).status_code for i in range(40)]
    assert 429 in codes
