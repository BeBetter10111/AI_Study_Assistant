"""Personal profile (GET/PATCH /me) and changing the password while logged in."""
import pytest

from app.education import SchoolStage, school_stage_for


@pytest.mark.parametrize(("grade", "stage"), [
    (None, None),
    (1, SchoolStage.PRIMARY),
    (5, SchoolStage.PRIMARY),
    (6, SchoolStage.LOWER_SECONDARY),
    (9, SchoolStage.LOWER_SECONDARY),
    (10, SchoolStage.UPPER_SECONDARY),
    (12, SchoolStage.UPPER_SECONDARY),
    (0, None),
    (13, None),
])
def test_school_stage_boundaries(grade, stage):
    assert school_stage_for(grade) is stage

from app.api.security.rate_limiter import limiter

PW = "firstpassword1"


@pytest.fixture(autouse=True)
def _no_rate_limit(monkeypatch):
    # The rate-limit counter is shared across tests (Redis is unavailable in CI -> use the in-memory counter).
    monkeypatch.setattr(limiter, "enabled", False)


async def _register(client, username="alice", email="alice@example.com", phone=None, full_name="Alice A"):
    body = {"username": username, "email": email, "password": PW, "full_name": full_name}
    if phone:
        body["phone"] = phone
    res = await client.post("/api/auth/register", json=body)
    assert res.status_code == 201, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


async def test_me_requires_login(app_client):
    assert (await app_client.get("/api/auth/me")).status_code == 401


async def test_me_returns_profile_without_secrets(app_client):
    headers = await _register(app_client)
    res = await app_client.get("/api/auth/me", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["username"] == "alice"
    assert data["email"] == "alice@example.com"
    assert data["full_name"] == "Alice A"
    assert data["role"] == "Student"
    assert "hashed_password" not in data


async def test_patch_updates_only_sent_fields_and_can_clear(app_client):
    headers = await _register(app_client, phone="0900000001")

    res = await app_client.patch("/api/auth/me", headers=headers, json={"full_name": "  Alice Nguyen  "})
    assert res.status_code == 200
    assert res.json()["full_name"] == "Alice Nguyen"
    assert res.json()["phone"] == "0900000001"  # Not submitted -> unchanged.

    res = await app_client.patch("/api/auth/me", headers=headers, json={"phone": ""})
    assert res.status_code == 200
    assert res.json()["phone"] is None

    res = await app_client.patch("/api/auth/me", headers=headers, json={"username": "alice2"})
    assert res.json()["username"] == "alice2"
    assert (await app_client.get("/api/auth/me", headers=headers)).json()["username"] == "alice2"


async def test_patch_cannot_change_email_or_role(app_client):
    headers = await _register(app_client)
    res = await app_client.patch(
        "/api/auth/me", headers=headers, json={"email": "evil@example.com", "role": "Admin"}
    )
    assert res.status_code == 200
    data = res.json()
    assert data["email"] == "alice@example.com"
    assert data["role"] == "Student"


async def test_patch_rejects_taken_username_but_allows_shared_phone(app_client):
    await _register(app_client, username="bob", email="bob@example.com", phone="0911111111")
    headers = await _register(app_client)

    res = await app_client.patch("/api/auth/me", headers=headers, json={"username": "bob"})
    assert res.status_code == 409
    # A phone number may be shared by several accounts (a family).
    res = await app_client.patch("/api/auth/me", headers=headers, json={"phone": "0911111111"})
    assert res.status_code == 200 and res.json()["phone"] == "0911111111"

    # Setting the username to its current value is not a conflict with itself.
    res = await app_client.patch("/api/auth/me", headers=headers, json={"username": "alice"})
    assert res.status_code == 200


async def test_patch_rejects_short_username(app_client):
    headers = await _register(app_client)
    res = await app_client.patch("/api/auth/me", headers=headers, json={"username": " a "})
    assert res.status_code == 422


async def test_change_password_flow(app_client):
    headers = await _register(app_client)

    wrong = await app_client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": "nope-nope", "new_password": "secondpassword2", "confirm_password": "secondpassword2"},
    )
    assert wrong.status_code == 400

    mismatch = await app_client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": PW, "new_password": "secondpassword2", "confirm_password": "different-one"},
    )
    assert mismatch.status_code == 400

    same = await app_client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": PW, "new_password": PW, "confirm_password": PW},
    )
    assert same.status_code == 400

    ok = await app_client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": PW, "new_password": "secondpassword2", "confirm_password": "secondpassword2"},
    )
    assert ok.status_code == 200
    new_headers = {"Authorization": f"Bearer {ok.json()['access_token']}"}

    # The old token is revoked; the new token works.
    assert (await app_client.get("/api/auth/me", headers=headers)).status_code == 401
    assert (await app_client.get("/api/auth/me", headers=new_headers)).status_code == 200

    assert (
        await app_client.post("/api/auth/login", json={"identifier": "alice", "password": PW})
    ).status_code == 401
    assert (
        await app_client.post("/api/auth/login", json={"identifier": "alice", "password": "secondpassword2"})
    ).status_code == 200


async def test_register_can_set_grade_and_series(app_client):
    body = {"username": "be_an", "email": "an@example.com", "password": PW, "grade_level": 2, "textbook_series": "ket_noi"}
    res = await app_client.post("/api/auth/register", json=body)
    assert res.status_code == 201, res.text
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    data = (await app_client.get("/api/auth/me", headers=headers)).json()
    assert data["grade_level"] == 2
    assert data["textbook_series"] == "ket_noi"


async def test_register_without_grade_is_adult_and_ignores_series(app_client):
    body = {"username": "adult", "email": "adult@example.com", "password": PW, "textbook_series": "ket_noi"}
    res = await app_client.post("/api/auth/register", json=body)
    assert res.status_code == 201, res.text
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    data = (await app_client.get("/api/auth/me", headers=headers)).json()
    assert data["grade_level"] is None
    assert data["textbook_series"] is None


@pytest.mark.parametrize("extra", [{"grade_level": 0}, {"grade_level": 13}, {"grade_level": 3, "textbook_series": "chung"},
                                   {"grade_level": 3, "textbook_series": "nope"}])
async def test_register_rejects_bad_grade_or_series(app_client, extra):
    body = {"username": "kid", "email": "kid@example.com", "password": PW, **extra}
    res = await app_client.post("/api/auth/register", json=body)
    assert res.status_code == 422, res.text


async def test_one_phone_number_can_register_several_accounts(app_client):
    await _register(app_client, username="mom", email="mom@example.com", phone="0912345678")
    await _register(app_client, username="dad", email="dad@example.com", phone="0912345678")
    await _register(app_client, username="sis", email="sis@example.com", phone="0912345678")
    for name in ("mom", "dad", "sis"):
        res = await app_client.post("/api/auth/login", json={"identifier": name, "password": PW})
        assert res.status_code == 200


async def test_register_still_rejects_taken_username_or_email(app_client):
    await _register(app_client, username="ann", email="ann@example.com")
    await _register(app_client, username="ben", email="ben@example.com")
    for body in ({"username": "ann", "email": "new@example.com"}, {"username": "new", "email": "ann@example.com"},
                 {"username": "ann", "email": "ben@example.com"}):   # matches two different accounts
        res = await app_client.post("/api/auth/register", json={**body, "password": PW})
        assert res.status_code == 409, res.text
