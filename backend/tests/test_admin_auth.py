"""Administrator authentication (AUTH-01..11, 15, 16) against real PostgreSQL."""
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.engine import make_url

import app.main as main_module
from app.core.config import ENV_FILES, settings
from app.core.database import SessionLocal
from app.main import app
from app.models.entities import AdminUser
from app.security import create_access_token, hash_password, verify_password

BACKEND = Path(__file__).resolve().parents[1]
SECRET = "test-only-secret-key-with-more-than-32-characters"
PASSWORD = "Test-Only-Passphrase-9"
client = TestClient(app)


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret_key", SECRET)
    # The limiter has its own tests; here it would cap logins at five a minute.
    monkeypatch.setattr(main_module, "rate_limit_policy", lambda method, path: None)


@pytest.fixture
def make_user():
    created = []

    def _make(role="ADMIN", active=True, password_hash=None):
        with SessionLocal() as db:
            user = AdminUser(username=f"auth-{uuid4().hex[:12]}", role=role, is_active=active,
                             password_hash=password_hash or hash_password(PASSWORD))
            db.add(user)
            db.commit()
            created.append(user.user_id)
            return user

    yield _make
    with SessionLocal() as db:
        db.execute(delete(AdminUser).where(AdminUser.user_id.in_(created)))
        db.commit()


def login(username, password=PASSWORD):
    return client.post("/api/v1/admin/login", json={"username": username, "password": password})


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def signed(user_id, role="ADMIN", key=SECRET, **overrides):
    now = datetime.now(timezone.utc)
    claims = {"sub": str(user_id), "role": role, "iat": now, "exp": now + timedelta(minutes=5),
              "iss": "rail-prs", "aud": "rail-prs-admin", **overrides}
    return jwt.encode(claims, key, algorithm="HS256")


def test_auth01_valid_credentials(make_user):
    user = make_user()
    response = login(f"  {user.username.upper()}  ")
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer" and body["expires_in"] == settings.access_token_expire_minutes * 60
    claims = jwt.decode(body["access_token"], SECRET, algorithms=["HS256"], audience="rail-prs-admin")
    assert claims["sub"] == str(user.user_id) and claims["role"] == "ADMIN"
    assert claims["exp"] - claims["iat"] == body["expires_in"]
    assert "password_hash" not in body["user"]


@pytest.mark.parametrize("unknown", [False, True], ids=["auth02-wrong-password", "auth03-unknown-user"])
def test_auth02_03_bad_credentials(make_user, unknown):
    user = make_user()
    response = login(f"nobody-{uuid4().hex}" if unknown else user.username, "not-the-password")
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid username or password"}


@pytest.mark.parametrize("body", [{}, {"username": "admin"}, {"password": "x"}, {"username": "admin", "password": ""}])
def test_auth04_missing_credentials(body):
    assert client.post("/api/v1/admin/login", json=body).status_code == 422


@pytest.mark.parametrize("path", ["/me", "/overview", "/stations", "/trains", "/runs", "/audit", "/booking-events"])
def test_auth05_11_no_token(path):
    response = client.get(f"/api/v1/admin{path}")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_every_admin_route_except_login_rejects_anonymous_requests():
    checked = 0
    for path, operations in app.openapi()["paths"].items():
        if not path.startswith("/api/v1/admin") or path.endswith("/login"):
            continue
        url = path.replace("{train_id}", "1").replace("{run_id}", "1").replace("{coach_id}", "1")
        for method in operations:
            assert client.request(method.upper(), url, json={}).status_code == 401, (method, path)
            checked += 1
    assert checked >= 15


@pytest.mark.parametrize("header", ["Bearer not-a-jwt", "Bearer a.b.c", "Basic YWRtaW46eA==", "Bearer"])
def test_auth06_malformed_token(header):
    assert client.get("/api/v1/admin/me", headers={"Authorization": header}).status_code == 401


def test_auth07_expired_token(make_user):
    token = signed(make_user().user_id, exp=datetime.now(timezone.utc) - timedelta(seconds=5))
    assert client.get("/api/v1/admin/me", headers=bearer(token)).status_code == 401


def test_auth08_tampered_or_foreign_tokens(make_user):
    user = make_user(role="VIEWER")
    header, _, signature = signed(user.user_id, role="VIEWER").split(".")
    forged_payload = signed(user.user_id, role="ADMIN", key="x" * 48).split(".")[1]
    for token in (
        f"{header}.{forged_payload}.{signature}",
        signed(user.user_id, key="y" * 48),
        jwt.encode({"sub": str(user.user_id), "role": "ADMIN"}, None, algorithm="none"),
        signed(user.user_id, aud="rail-prs-passenger"),
        signed(user.user_id, iss="someone-else"),
    ):
        assert client.get("/api/v1/admin/me", headers=bearer(token)).status_code == 401


def test_auth09_valid_token_reaches_admin_endpoints(make_user):
    token = login(make_user().username).json()["access_token"]
    for path in ("/me", "/overview", "/audit"):
        assert client.get(f"/api/v1/admin{path}", headers=bearer(token)).status_code == 200


def test_auth10_non_admin_role_token_is_forbidden(make_user):
    """There are no passenger accounts; this is the strongest case: a validly signed
    passenger-role token whose subject collides with a real administrator's id."""
    token = signed(make_user().user_id, role="PASSENGER")
    for path in ("/me", "/overview", "/audit"):
        assert client.get(f"/api/v1/admin{path}", headers=bearer(token)).status_code == 403


def test_auth10_passenger_booking_reference_is_not_a_token():
    response = client.get("/api/v1/admin/overview", headers=bearer("RPRS-" + "A" * 32))
    assert response.status_code == 401


def test_viewer_cannot_write_or_read_admin_only_data(make_user):
    token = login(make_user(role="VIEWER").username).json()["access_token"]
    assert client.get("/api/v1/admin/overview", headers=bearer(token)).status_code == 200
    assert client.get("/api/v1/admin/audit", headers=bearer(token)).status_code == 403
    body = {"station_code": "ZZZ", "station_name": "Nope"}
    assert client.post("/api/v1/admin/stations", headers=bearer(token), json=body).status_code == 403


def test_inactive_account_cannot_sign_in_or_reuse_a_token(make_user):
    user = make_user(active=False)
    assert login(user.username).status_code == 403
    assert login(user.username, "wrong").status_code == 401
    assert client.get("/api/v1/admin/me", headers=bearer(signed(user.user_id))).status_code == 401


def test_unsupported_stored_hash_is_401_not_500(make_user):
    assert login(make_user(password_hash="not-an-argon2-hash").username).status_code == 401


@pytest.mark.parametrize("secret", ["", "too-short", " " * 40])
def test_auth16_missing_or_weak_secret_fails_closed(make_user, monkeypatch, secret):
    user = make_user()
    token = signed(user.user_id)
    monkeypatch.setattr(settings, "jwt_secret_key", secret)
    with pytest.raises(RuntimeError):
        create_access_token("1", "ADMIN")
    for response in (login(user.username), client.get("/api/v1/admin/me", headers=bearer(token))):
        assert response.status_code == 503
        assert response.json()["detail"]["code"] == "AUTH_NOT_CONFIGURED"


def test_env_files_do_not_depend_on_the_working_directory():
    assert ENV_FILES == (BACKEND.parent / ".env", BACKEND / ".env")


# --- AUTH-15: the real bootstrap command against a freshly migrated database ---

@pytest.fixture
def empty_database():
    url = make_url(os.environ["DATABASE_URL"])
    name = f"railprs_bootstrap_{uuid4().hex[:10]}"
    server = create_engine(url, isolation_level="AUTOCOMMIT")
    try:
        with server.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{name}"'))
    except Exception as exc:  # no CREATEDB privilege
        server.dispose()
        pytest.skip(f"cannot create a scratch database: {type(exc).__name__}")
    fresh = url.set(database=name).render_as_string(hide_password=False)
    env = {**os.environ, "DATABASE_URL": fresh, "JWT_SECRET_KEY": SECRET, "BOOKING_REFERENCE_PEPPER": "p" * 40}
    engine = create_engine(fresh)
    try:
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                       cwd=BACKEND, env=env, check=True, capture_output=True)
        yield env, engine
    finally:
        engine.dispose()
        with server.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        server.dispose()


def bootstrap(env, username, password=PASSWORD):
    return subprocess.run(
        [sys.executable, "-m", "app.bootstrap_admin"], cwd=BACKEND, capture_output=True, text=True,
        stdin=subprocess.DEVNULL,
        env={**env, "ADMIN_BOOTSTRAP_USERNAME": username, "ADMIN_BOOTSTRAP_PASSWORD": password},
    )


def accounts(engine):
    with engine.connect() as connection:
        return connection.execute(
            select(AdminUser.username, AdminUser.role, AdminUser.is_active, AdminUser.password_hash)
            .order_by(AdminUser.user_id)).all()


def test_auth15_bootstrap_is_idempotent(empty_database):
    env, engine = empty_database
    first = bootstrap(env, "  FirstAdmin ")
    assert first.returncode == 0, first.stderr
    (username, role, active, stored) = accounts(engine)[0]
    assert (username, role, active) == ("firstadmin", "ADMIN", True)
    assert stored.startswith("$argon2") and verify_password(PASSWORD, stored)

    for name, password in (("firstadmin", "A-Different-Passphrase-1"), ("second-admin", PASSWORD)):
        again = bootstrap(env, name, password)
        assert again.returncode == 0 and "nothing was changed" in again.stdout
    assert len(accounts(engine)) == 1
    assert accounts(engine)[0].password_hash == stored
    assert PASSWORD not in first.stdout + first.stderr


@pytest.mark.parametrize("username,password,message", [
    ("", PASSWORD, "ADMIN_BOOTSTRAP_USERNAME"),
    ("ab", PASSWORD, "3-80"),
    ("admin", "", "ADMIN_BOOTSTRAP_PASSWORD"),
    ("admin", "short", "12-256"),
    ("admin", "x" * 257, "12-256"),
])
def test_bootstrap_rejects_incomplete_configuration(empty_database, username, password, message):
    env, engine = empty_database
    result = bootstrap(env, username, password)
    assert result.returncode != 0 and message in result.stderr
    assert accounts(engine) == []


def test_bootstrap_never_modifies_a_non_admin_account(empty_database):
    env, engine = empty_database
    with engine.begin() as connection:
        connection.execute(AdminUser.__table__.insert().values(
            username="admin", password_hash="unchanged", role="VIEWER"))
    result = bootstrap(env, "admin")
    assert result.returncode != 0 and "never modifies" in result.stderr
    assert [tuple(row) for row in accounts(engine)] == [("admin", "VIEWER", True, "unchanged")]


def test_bootstrap_reports_database_errors_without_secrets(empty_database):
    env, _ = empty_database
    broken = make_url(env["DATABASE_URL"]).set(database="does_not_exist").render_as_string(hide_password=False)
    result = bootstrap({**env, "DATABASE_URL": broken}, "admin")
    assert result.returncode != 0 and "Database error" in result.stderr
    assert PASSWORD not in result.stderr and "argon2" not in result.stderr and "Traceback" not in result.stderr
