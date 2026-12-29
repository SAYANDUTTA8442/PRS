from datetime import date, datetime, time, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.core.database import SessionLocal
from app.main import app
from app.models.entities import RunStop, Station, Train, TrainRun
from app.schemas import BookingCreate
from app.services.reservation_service import InvalidJourney, create_booking


def test_past_departure_is_not_searchable_available_or_bookable():
    token = uuid4().hex[:8].upper()
    journey_date = date.today() - timedelta(days=1)
    ist = timezone(timedelta(hours=5, minutes=30))
    db = SessionLocal()
    station_ids, train_id, run_id = [], None, None
    try:
        source = Station(station_code=f"Z{token}A", station_name="Past Source", city="Test", state="Bihar")
        destination = Station(station_code=f"Z{token}B", station_name="Past Destination", city="Test", state="Bihar")
        train = Train(train_number=f"Z{token}", train_name="Past Run Regression", train_type="TEST")
        db.add_all([source, destination, train])
        db.flush()
        station_ids, train_id = [source.station_id, destination.station_id], train.train_id
        run = TrainRun(train_id=train_id, journey_date=journey_date, run_status="SCHEDULED")
        db.add(run)
        db.flush()
        run_id = run.run_id
        db.add_all([
            RunStop(run_id=run_id, station_id=source.station_id, stop_sequence=1,
                    departure_time=datetime.combine(journey_date, time(8, 0), tzinfo=ist)),
            RunStop(run_id=run_id, station_id=destination.station_id, stop_sequence=2,
                    arrival_time=datetime.combine(journey_date, time(10, 0), tzinfo=ist)),
        ])
        db.commit()
        client = TestClient(app)
        search = client.get("/api/v1/trains/search", params={
            "from_code": source.station_code, "to_code": destination.station_code,
            "journey_date": journey_date.isoformat(),
        })
        assert search.status_code == 200 and search.json() == []
        availability = client.get(f"/api/v1/runs/{run_id}/availability", params={
            "from_code": source.station_code, "to_code": destination.station_code,
        })
        assert availability.status_code == 409
        assert availability.json()["detail"]["code"] == "DEPARTURE_PASSED"
        rejected = client.post(
            f"/api/v1/runs/{run_id}/bookings",
            headers={"Idempotency-Key": f"past-api-{token}"},
            json={
                "source_code": source.station_code,
                "destination_code": destination.station_code,
                "class_code": "SL",
                "passengers": [{"name": "Past API Passenger", "age": 30}],
            },
        )
        assert rejected.status_code == 409
        assert rejected.json()["detail"]["code"] == "DEPARTURE_PASSED"

        with pytest.raises(InvalidJourney, match="already departed"):
            create_booking(db, run_id, BookingCreate(
                source_code=source.station_code, destination_code=destination.station_code,
                class_code="SL", passengers=[{"name": "Past Passenger", "age": 30}],
            ), f"past-run-{token}")
    finally:
        db.rollback()
        if run_id is not None:
            db.execute(delete(RunStop).where(RunStop.run_id == run_id))
            db.execute(delete(TrainRun).where(TrainRun.run_id == run_id))
        if train_id is not None:
            db.execute(delete(Train).where(Train.train_id == train_id))
        if station_ids:
            db.execute(delete(Station).where(Station.station_id.in_(station_ids)))
        db.commit()
        db.close()
