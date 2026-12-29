from datetime import date, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.core.config import settings
from app.core.database import SessionLocal
from app.main import app
from app.models.entities import AdminUser, AuditLog, RunStop, Station, Train, TrainRun, TrainStop
from app.security import create_access_token, hash_password


def test_route_management_and_train_run_scheduling(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret_key", "test-only-secret-key-with-more-than-32-characters")
    token = uuid4().hex[:8].upper()
    username = f"ops-{token.lower()}"
    db = SessionLocal()
    user_id = train_id = None
    station_ids = []
    run_id = None
    try:
        user = AdminUser(username=username, password_hash=hash_password("Correct-Horse-Battery-9"), role="ADMIN")
        stations = [
            Station(station_code=f"R{token}{index}", station_name=f"Route Test Station {index}", city="Test", state="Bihar")
            for index in range(1, 4)
        ]
        train = Train(train_number=f"R{token}", train_name="Route Test Express", train_type="TEST")
        db.add_all([user, *stations, train])
        db.flush()
        user_id, train_id = user.user_id, train.train_id
        station_ids = [station.station_id for station in stations]
        db.commit()
    finally:
        db.close()

    client = TestClient(app)
    headers = {"Authorization": "Bearer " + create_access_token(str(user_id), "ADMIN")}
    journey_date = date.today() + timedelta(days=20)
    route = {
        "stops": [
            {"station_id": station_ids[0], "stop_sequence": 1, "departure_time": "22:30:00", "day_offset": 0},
            {"station_id": station_ids[1], "stop_sequence": 2, "arrival_time": "23:45:00", "departure_time": "23:50:00", "day_offset": 0},
            {"station_id": station_ids[2], "stop_sequence": 3, "arrival_time": "01:15:00", "day_offset": 1},
        ]
    }
    try:
        invalid = client.put(
            f"/api/v1/admin/trains/{train_id}/stops",
            headers=headers,
            json={"stops": route["stops"][:1]},
        )
        assert invalid.status_code == 422

        backwards = {"stops": [dict(item) for item in route["stops"]]}
        backwards["stops"][1]["arrival_time"] = "21:00:00"
        invalid_order = client.put(f"/api/v1/admin/trains/{train_id}/stops", headers=headers, json=backwards)
        assert invalid_order.status_code == 422

        saved_route = client.put(f"/api/v1/admin/trains/{train_id}/stops", headers=headers, json=route)
        assert saved_route.status_code == 200, saved_route.text
        assert [row["stop_sequence"] for row in saved_route.json()] == [1, 2, 3]

        scheduled = client.post(
            "/api/v1/admin/runs",
            headers=headers,
            json={"train_id": train_id, "journey_date": journey_date.isoformat()},
        )
        assert scheduled.status_code == 201, scheduled.text
        body = scheduled.json()
        run_id = body["run_id"]
        assert body["run_status"] == "SCHEDULED"
        assert len(body["stops"]) == 3
        assert body["stops"][0]["departure_time"].endswith("+05:30")
        assert body["stops"][2]["arrival_time"].startswith((journey_date + timedelta(days=1)).isoformat())

        duplicate = client.post(
            "/api/v1/admin/runs",
            headers=headers,
            json={"train_id": train_id, "journey_date": journey_date.isoformat()},
        )
        assert duplicate.status_code == 409

        changed_route = client.put(f"/api/v1/admin/trains/{train_id}/stops", headers=headers, json=route)
        assert changed_route.status_code == 409

        listed = client.get(f"/api/v1/admin/runs?journey_date={journey_date.isoformat()}", headers=headers)
        assert listed.status_code == 200
        assert any(item["run_id"] == run_id for item in listed.json())

        db = SessionLocal()
        try:
            actions = db.execute(
                select(AuditLog.action).where(
                    AuditLog.actor_user_id == user_id,
                    AuditLog.entity_type.in_(["TRAIN", "TRAIN_RUN"]),
                )
            ).scalars().all()
            assert "REPLACE_ROUTE" in actions
            assert "SCHEDULE_RUN" in actions
        finally:
            db.close()
    finally:
        cleanup = SessionLocal()
        try:
            if run_id is not None:
                cleanup.execute(delete(RunStop).where(RunStop.run_id == run_id))
                cleanup.execute(delete(TrainRun).where(TrainRun.run_id == run_id))
            cleanup.execute(delete(TrainStop).where(TrainStop.train_id == train_id))
            if user_id is not None:
                cleanup.execute(delete(AuditLog).where(AuditLog.actor_user_id == user_id))
                cleanup.execute(delete(AdminUser).where(AdminUser.user_id == user_id))
            if train_id is not None:
                cleanup.execute(delete(Train).where(Train.train_id == train_id))
            if station_ids:
                cleanup.execute(delete(Station).where(Station.station_id.in_(station_ids)))
            cleanup.commit()
        finally:
            cleanup.close()
