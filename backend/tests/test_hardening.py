from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.database import SessionLocal
from app.main import app
from app.models.entities import Station
from app.services.reservation_service import InvalidJourney, create_booking
from tests.test_departure_and_replay import _make_run


@pytest.mark.parametrize("key", ["1", "a" * 40, "short-but-unique-key"])
def test_guessable_idempotency_keys_are_rejected(key, monkeypatch):
    import app.main as main_module

    monkeypatch.setattr(main_module, "rate_limit_policy", lambda method, path: None)
    response = TestClient(app).post(
        "/api/v1/runs/1/bookings",
        headers={"Idempotency-Key": key},
        json={"source_code": "AA", "destination_code": "BB", "passengers": [{"name": "A"}]},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "WEAK_IDEMPOTENCY_KEY"


def test_inactive_station_cannot_be_booked():
    with SessionLocal() as db:
        run_id, source, _, payload = _make_run(db)
        db.execute(select(Station).where(
            Station.station_id == source.station_id)).scalar_one().is_active = False
        db.commit()
        with pytest.raises(InvalidJourney):
            create_booking(db, run_id, payload, str(uuid4()))


def test_past_run_date_is_judged_in_india(monkeypatch):
    from app.api.v1 import admin
    from app.schemas import TrainRunCreate

    class LateEveningUtc(datetime):
        @classmethod
        def now(cls, tz=None):  # 20:00 UTC is already 01:30 the next day in India
            return datetime(2030, 1, 1, 20, 0, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(admin, "datetime", LateEveningUtc)
    with pytest.raises(admin.HTTPException) as error:
        admin.create_train_run(TrainRunCreate(train_id=1, journey_date="2030-01-01"), None, None)
    assert error.value.status_code == 422


def test_unhandled_error_keeps_cors_and_request_id():
    path = f"/_test_boom_{uuid4().hex}"

    @app.get(path)
    def boom():
        raise RuntimeError("secret detail")

    response = TestClient(app).get(path, headers={"Origin": "http://localhost:5173"})
    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert response.headers["x-request-id"]
    assert "secret detail" not in response.text


def test_patch_preflight_is_allowed():
    response = TestClient(app).options("/api/v1/admin/runs/1/status", headers={
        "Origin": "http://localhost:5173", "Access-Control-Request-Method": "PATCH"})
    assert response.status_code == 200


def test_pnr_collision_is_retried(monkeypatch):
    from app.services import reservation_service as service

    with SessionLocal() as db:
        run_id, _, _, payload = _make_run(db)
        taken = create_booking(db, run_id, payload, str(uuid4()))["pnr"]
        other_run, _, _, other_payload = _make_run(db)
        values = iter([taken, str(uuid4().int)[:10]])
        monkeypatch.setattr(service, "_new_pnr", lambda: next(values))
        assert create_booking(db, other_run, other_payload, str(uuid4()))["pnr"] != taken


def test_booking_reference_is_stored_only_as_a_verifier_and_replays():
    from app.models.entities import Booking

    with SessionLocal() as db:
        run_id, _, _, payload = _make_run(db)
        key = str(uuid4())
        first = create_booking(db, run_id, payload, key)
        again = create_booking(db, run_id, payload, key)
        assert again["booking_reference"] == first["booking_reference"]
        row = db.execute(select(Booking).where(Booking.pnr == first["pnr"])).scalar_one()
        stored = [str(getattr(row, c.key)) for c in Booking.__table__.columns]
        assert first["booking_reference"] not in stored


def test_replay_still_works_after_departure():
    """The browser never expires an uncertain attempt, so a late retry must replay."""
    from datetime import timedelta

    from app.models.entities import RunStop

    with SessionLocal() as db:
        run_id, _, _, payload = _make_run(db)
        key = str(uuid4())
        first = create_booking(db, run_id, payload, key)
        stop = db.execute(select(RunStop).where(
            RunStop.run_id == run_id, RunStop.stop_sequence == 1)).scalar_one()
        stop.departure_time = datetime.now(timezone.utc) - timedelta(days=2)
        db.commit()
        assert create_booking(db, run_id, payload, key)["pnr"] == first["pnr"]
