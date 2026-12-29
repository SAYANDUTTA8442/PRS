from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.core.config import settings
from app.core.database import SessionLocal
from app.main import app
from app.models.entities import AdminUser, AuditLog, Station
from app.security import create_access_token, hash_password, verify_password


def test_password_hash_is_salted_and_verifiable():
    first = hash_password("Correct-Horse-Battery-9")
    second = hash_password("Correct-Horse-Battery-9")
    assert first != second
    assert verify_password("Correct-Horse-Battery-9", first)
    assert not verify_password("wrong-password", first)


def test_short_password_is_rejected():
    with pytest.raises(ValueError):
        hash_password("short")


def test_admin_login_rbac_and_station_audit(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret_key", "test-only-secret-key-with-more-than-32-characters")
    username = f"admin-{uuid4().hex[:10]}"
    db = SessionLocal()
    try:
        db.add(AdminUser(username=username, password_hash=hash_password("Correct-Horse-Battery-9"), role="ADMIN"))
        db.commit()
        user = db.execute(select(AdminUser).where(AdminUser.username == username)).scalar_one()
        user_id = user.user_id
        db.commit()
    finally:
        db.close()

    client = TestClient(app)
    try:
        assert client.get("/api/v1/admin/overview").status_code == 401
        login = client.post("/api/v1/admin/login", json={"username": username, "password": "Correct-Horse-Battery-9"})
        assert login.status_code == 200
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        created = client.post(
            "/api/v1/admin/stations",
            headers=headers,
            json={"station_code": f"X{uuid4().hex[:5].upper()}", "station_name": "Test Admin Station"},
        )
        assert created.status_code == 201
        audit = client.get("/api/v1/admin/audit", headers=headers)
        assert audit.status_code == 200
        assert any(row["entity_type"] == "STATION" for row in audit.json())
    finally:
        cleanup = SessionLocal()
        try:
            cleanup.execute(delete(AuditLog).where(AuditLog.actor_user_id == user_id))
            cleanup.execute(delete(AdminUser).where(AdminUser.user_id == user_id))
            cleanup.commit()
        finally:
            cleanup.close()
