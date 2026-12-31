from datetime import date, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.database import SessionLocal
from app.main import app
from app.models.entities import AdminUser, TrainRun
from app.security import create_access_token, hash_password


def test_train_edit_delete_and_run_guard(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret_key", "test-only-secret-key-with-more-than-32-characters")
    tag = uuid4().hex[:7].upper()
    with SessionLocal() as db:
        user = AdminUser(username=f"trn-{tag.lower()}", password_hash=hash_password("Correct-Horse-Battery-9"), role="ADMIN")
        db.add(user)
        db.commit()
        headers = {"Authorization": "Bearer " + create_access_token(str(user.user_id), "ADMIN")}

    client = TestClient(app)
    created = client.post("/api/v1/admin/trains", headers=headers, json={"train_number": f"T{tag}", "train_name": "Old Express"})
    assert created.status_code == 201
    train_id = created.json()["train_id"]
    url = f"/api/v1/admin/trains/{train_id}"

    updated = client.put(url, headers=headers, json={"train_number": f"T{tag}", "train_name": "New Express", "is_active": False})
    assert updated.status_code == 200 and updated.json()["train_name"] == "New Express"

    with SessionLocal() as db:
        run = TrainRun(train_id=train_id, journey_date=date.today() + timedelta(days=5), run_status="SCHEDULED")
        db.add(run)
        db.commit()
        assert client.delete(url, headers=headers).status_code == 409
        db.delete(run)
        db.commit()

    assert client.delete(url, headers=headers).status_code == 204
    assert client.delete(url, headers=headers).status_code == 404
