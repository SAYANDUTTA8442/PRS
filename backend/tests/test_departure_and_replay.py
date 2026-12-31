from datetime import datetime, timedelta, timezone
from threading import Thread
from time import sleep
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.entities import (
    Booking, RunBerth, RunCoach, RunStop, Station, Train, TrainRun,
)
from app.schemas import BookingCreate
from app.security import booking_reference_digest, derive_booking_reference
from app.services.reservation_service import (
    CancellationNotAllowed, _request_hash, cancel_passenger, create_booking,
)


def _make_run(db):
    token = uuid4().hex[:8].upper()
    departure = datetime.now(timezone.utc) + timedelta(days=3)
    source = Station(station_code=f"Y{token}A", station_name="Source")
    destination = Station(station_code=f"Y{token}B", station_name="Destination")
    train = Train(train_number=f"Y{token}", train_name="Regression")
    db.add_all([source, destination, train])
    db.flush()
    run = TrainRun(train_id=train.train_id, journey_date=departure.date())
    db.add(run)
    db.flush()
    db.add_all([
        RunStop(run_id=run.run_id, station_id=source.station_id, stop_sequence=1,
                departure_time=departure),
        RunStop(run_id=run.run_id, station_id=destination.station_id, stop_sequence=2,
                arrival_time=departure + timedelta(hours=2)),
    ])
    coach = RunCoach(run_id=run.run_id, coach_number="S1", class_code="SL")
    db.add(coach)
    db.flush()
    db.add(RunBerth(run_coach_id=coach.run_coach_id, berth_number=1, berth_type="LB"))
    db.commit()
    payload = BookingCreate(source_code=source.station_code,
                            destination_code=destination.station_code,
                            passengers=[{"name": "A"}])
    return run.run_id, source, destination, payload


def test_cancellation_is_refused_after_departure():
    with SessionLocal() as db:
        run_id, _, _, payload = _make_run(db)
        booked = create_booking(db, run_id, payload, str(uuid4()))
        stop = db.execute(select(RunStop).where(
            RunStop.run_id == run_id, RunStop.stop_sequence == 1)).scalar_one()
        stop.departure_time = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
        with pytest.raises(CancellationNotAllowed, match="departed"):
            cancel_passenger(db, booked["pnr"], booked["passengers"][0]["passenger_id"])


def test_retry_waiting_on_the_run_lock_replays_the_committed_booking():
    with SessionLocal() as db:
        run_id, source, destination, payload = _make_run(db)
        key, outcome = str(uuid4()), {}

        def retry():
            with SessionLocal() as other:
                try:
                    outcome["result"] = create_booking(other, run_id, payload, key)
                except Exception as exc:  # surfaced by the assertion below
                    outcome["error"] = exc

        run = db.execute(select(TrainRun).where(
            TrainRun.run_id == run_id).with_for_update()).scalar_one()
        thread = Thread(target=retry)
        thread.start()
        sleep(0.5)  # the retry has missed the key and is now waiting on the lock
        pnr = str(uuid4().int)[:10]
        db.add(Booking(
            pnr=pnr, booking_reference_hash=booking_reference_digest(
                derive_booking_reference(key, _request_hash(payload, run_id))),
            idempotency_key=key, request_hash=_request_hash(payload, run_id),
            run_id=run_id, source_station_id=source.station_id,
            destination_station_id=destination.station_id,
            source_sequence=1, destination_sequence=2, class_code="SL",
        ))
        run.run_status = "BOARDING"
        db.commit()
        thread.join(10)
        assert "error" not in outcome, outcome.get("error")
        assert outcome["result"]["pnr"] == pnr
