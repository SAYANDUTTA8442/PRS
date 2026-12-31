from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.database import SessionLocal
from app.main import app
from app.models.entities import AdminUser, Station, Train, TrainStop
from app.security import create_access_token, hash_password


def test_station_edit_delete_and_in_use_guard(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret_key", "test-only-secret-key-with-more-than-32-characters")
    tag = uuid4().hex[:7].upper()
    with SessionLocal() as db:
        users = {role: AdminUser(username=f"{role.lower()}-{tag.lower()}", password_hash=hash_password("Correct-Horse-Battery-9"), role=role)
                 for role in ("ADMIN", "OPERATIONS")}
        db.add_all(users.values())
        db.commit()
        headers = {role: {"Authorization": "Bearer " + create_access_token(str(u.user_id), role)} for role, u in users.items()}

    client = TestClient(app)
    admin, ops = headers["ADMIN"], headers["OPERATIONS"]
    created = client.post("/api/v1/admin/stations", headers=admin, json={"station_code": f"S{tag}", "station_name": "Old Name"})
    assert created.status_code == 201
    url = f"/api/v1/admin/stations/{created.json()['station_id']}"

    updated = client.put(url, headers=ops, json={"station_code": f"S{tag}", "station_name": "New Name", "is_active": False})
    assert updated.status_code == 200
    assert updated.json()["station_name"] == "New Name" and updated.json()["is_active"] is False
    assert client.delete(url, headers=ops).status_code == 403

    with SessionLocal() as db:
        train = Train(train_number=f"T{tag}", train_name="Guard Express")
        db.add(train)
        db.flush()
        stop = TrainStop(train_id=train.train_id, station_id=created.json()["station_id"], stop_sequence=1, departure_time="10:00", day_offset=0)
        db.add(stop)
        db.commit()
        assert client.delete(url, headers=admin).status_code == 409
        db.delete(stop)
        db.flush()
        db.delete(train)
        db.commit()

    assert client.delete(url, headers=admin).status_code == 204
    assert client.delete(url, headers=admin).status_code == 404
