"""Real PostgreSQL tests for transactional reservation invariants.

These tests intentionally run against PostgreSQL: SQLite cannot validate
PostgreSQL INT4RANGE overlap operators, GiST exclusion constraints or row locks.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import IntegrityError

from app.api.v1.admin import transition_run_status
from app.core.database import SessionLocal
from app.models.entities import (
    AdminUser,
    AuditLog,
    BerthOccupancy,
    Booking,
    BookingEvent,
    BookingPassenger,
    Reservation,
    RunBerth,
    RunCoach,
    RunStop,
    Station,
    Train,
    TrainRun,
)
from app.schemas import BookingCreate, RunStatusUpdate
from app.security import booking_reference_digest, legacy_booking_reference_digest
from app.services.reservation_service import (
    CancellationNotAllowed,
    IdempotencyConflict,
    ReservationConflict,
    authenticate_booking_reference, cancel_passenger, create_booking,
)


@pytest.fixture
def postgres_scenario():
    """Create an isolated fictional train run with one berth."""
    token = uuid4().hex[:8].upper()
    db = SessionLocal()
    station_codes = [f"T{token}{i}" for i in range(1, 5)]
    stations = [
        Station(
            station_code=code,
            station_name=f"Integration Test Station {i}",
            city="Test City",
            state="Test State",
        )
        for i, code in enumerate(station_codes, start=1)
    ]
    train = Train(
        train_number=f"T{token}",
        train_name="Integration Test Express",
        train_type="TEST",
    )
    try:
        db.add_all(stations)
        db.add(train)
        db.flush()

        run = TrainRun(
            train_id=train.train_id,
            journey_date=date.today() + timedelta(days=30),
            run_status="SCHEDULED",
        )
        db.add(run)
        db.flush()

        india_tz = ZoneInfo("Asia/Kolkata")
        db.add_all([
            RunStop(
                run_id=run.run_id,
                station_id=station.station_id,
                stop_sequence=index,
                departure_time=(
                    datetime.combine(run.journey_date, time(7 + index, 0), tzinfo=india_tz)
                    if index < 4 else None
                ),
                arrival_time=(
                    datetime.combine(run.journey_date, time(11, 30), tzinfo=india_tz)
                    if index == 3 else None
                ),
            )
            for index, station in enumerate(stations, start=1)
        ])
        coach = RunCoach(run_id=run.run_id, coach_number="S1", class_code="SL")
        db.add(coach)
        db.flush()
        berth = RunBerth(
            run_coach_id=coach.run_coach_id,
            berth_number=1,
            berth_type="LB",
        )
        db.add(berth)
        db.commit()

        scenario = {
            "run_id": run.run_id,
            "source_code": station_codes[0],
            "middle_code": station_codes[1],
            "destination_code": station_codes[2],
            "berth_id": berth.run_berth_id,
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    yield scenario

    cleanup = SessionLocal()
    try:
        run_id = scenario["run_id"]
        coach_ids = select(RunCoach.run_coach_id).where(RunCoach.run_id == run_id)
        berth_ids = select(RunBerth.run_berth_id).where(RunBerth.run_coach_id.in_(coach_ids))
        booking_ids = select(Booking.booking_id).where(Booking.run_id == run_id)

        cleanup.execute(delete(BerthOccupancy).where(BerthOccupancy.run_berth_id.in_(berth_ids)))
        cleanup.execute(delete(Reservation).where(Reservation.run_berth_id.in_(berth_ids)))
        cleanup.execute(delete(BookingPassenger).where(BookingPassenger.booking_id.in_(booking_ids)))
        cleanup.execute(delete(BookingEvent).where(BookingEvent.booking_id.in_(booking_ids)))
        cleanup.execute(delete(Booking).where(Booking.run_id == run_id))
        cleanup.execute(delete(RunBerth).where(RunBerth.run_coach_id.in_(coach_ids)))
        cleanup.execute(delete(RunCoach).where(RunCoach.run_id == run_id))
        cleanup.execute(delete(RunStop).where(RunStop.run_id == run_id))
        cleanup.execute(delete(TrainRun).where(TrainRun.run_id == run_id))
        cleanup.execute(delete(Train).where(Train.train_number == f"T{token}"))
        cleanup.execute(delete(Station).where(Station.station_code.in_(station_codes)))
        cleanup.commit()
    finally:
        cleanup.close()


def payload(source: str, destination: str, passenger_name: str = "Test Passenger", preference: str | None = None):
    return BookingCreate(
        source_code=source,
        destination_code=destination,
        class_code="SL",
        passengers=[{"name": passenger_name, "age": 28, "gender": "FEMALE", "preference": preference}],
    )


def test_same_idempotency_key_replays_same_booking(postgres_scenario):
    scenario = postgres_scenario
    key = f"retry-{uuid4().hex}"
    request = payload(scenario["source_code"], scenario["destination_code"])

    first_db = SessionLocal()
    try:
        first = create_booking(first_db, scenario["run_id"], request, key)
    finally:
        first_db.close()

    second_db = SessionLocal()
    try:
        second = create_booking(second_db, scenario["run_id"], request, key)
    finally:
        second_db.close()

    assert first["pnr"] == second["pnr"]
    assert first["booking_reference"] == second["booking_reference"]
    assert first["pnr"].isdigit() and len(first["pnr"]) == 10
    assert first["booking_reference"].startswith("RPRS-")
    assert second["passenger_count"] == 1
    assert second["ticket"]["train_name"] == "Integration Test Express"
    assert second["ticket"]["source_code"] == scenario["source_code"]
    assert second["ticket"]["destination_code"] == scenario["destination_code"]
    assert second["ticket"]["source_departure_time"].astimezone(ZoneInfo("Asia/Kolkata")).strftime("%H:%M") == "08:00"
    assert second["ticket"]["destination_arrival_time"].astimezone(ZoneInfo("Asia/Kolkata")).strftime("%H:%M") == "11:30"
    assert second["ticket"]["class_code"] == "SL"
    assert second["ticket"]["total_fare"] == "0.00"
    assert second["passengers"][0]["age"] == 28
    assert second["passengers"][0]["gender"] == "FEMALE"


def test_reusing_idempotency_key_with_changed_payload_conflicts(postgres_scenario):
    scenario = postgres_scenario
    key = f"mismatch-{uuid4().hex}"
    first_db = SessionLocal()
    try:
        create_booking(
            first_db,
            scenario["run_id"],
            payload(scenario["source_code"], scenario["destination_code"], "First"),
            key,
        )
    finally:
        first_db.close()

    second_db = SessionLocal()
    try:
        with pytest.raises(IdempotencyConflict):
            create_booking(
                second_db,
                scenario["run_id"],
                payload(scenario["source_code"], scenario["destination_code"], "Different"),
                key,
            )
    finally:
        second_db.close()


def test_preferred_berth_is_returned_in_ticket_details(postgres_scenario):
    scenario = postgres_scenario
    db = SessionLocal()
    try:
        result = create_booking(
            db,
            scenario["run_id"],
            payload(scenario["source_code"], scenario["destination_code"], "Preference Passenger", "LB"),
            f"preference-{uuid4().hex}",
        )
        passenger = result["passengers"][0]
        assert passenger["preference"] == "LB"
        assert passenger["berth_type"] == "LB"
        assert passenger["status"] == "CONFIRMED"
    finally:
        db.close()


def test_adjacent_segments_can_reuse_same_berth(postgres_scenario):
    scenario = postgres_scenario
    first_db = SessionLocal()
    try:
        first = create_booking(
            first_db,
            scenario["run_id"],
            payload(scenario["source_code"], scenario["middle_code"], "First Segment"),
            f"adjacent-a-{uuid4().hex}",
        )
    finally:
        first_db.close()

    second_db = SessionLocal()
    try:
        second = create_booking(
            second_db,
            scenario["run_id"],
            payload(scenario["middle_code"], scenario["destination_code"], "Second Segment"),
            f"adjacent-b-{uuid4().hex}",
        )
    finally:
        second_db.close()

    assert first["passengers"][0]["berth_number"] == second["passengers"][0]["berth_number"] == 1


def test_failed_multi_passenger_booking_rolls_back_everything(postgres_scenario):
    scenario = postgres_scenario
    key = f"rollback-{uuid4().hex}"
    request = BookingCreate(
        source_code=scenario["source_code"],
        destination_code=scenario["destination_code"],
        class_code="SL",
        passengers=[
            {"name": "Passenger One", "age": 28},
            {"name": "Passenger Two", "age": 29},
        ],
    )
    db = SessionLocal()
    try:
        with pytest.raises(ReservationConflict):
            create_booking(db, scenario["run_id"], request, key)
    finally:
        db.close()

    verify = SessionLocal()
    try:
        booking_count = verify.execute(
            select(func.count(Booking.booking_id)).where(Booking.idempotency_key == key)
        ).scalar_one()
        occupancy_count = verify.execute(
            select(func.count(BerthOccupancy.occupancy_id)).where(
                BerthOccupancy.run_berth_id == scenario["berth_id"]
            )
        ).scalar_one()
        assert booking_count == 0
        assert occupancy_count == 0
    finally:
        verify.close()


def test_concurrent_overlapping_bookings_cannot_double_allocate(postgres_scenario):
    scenario = postgres_scenario
    barrier = Barrier(2)

    def attempt(index: int):
        db = SessionLocal()
        try:
            barrier.wait(timeout=10)
            return create_booking(
                db,
                scenario["run_id"],
                payload(scenario["source_code"], scenario["destination_code"], f"Concurrent {index}"),
                f"concurrent-{index}-{uuid4().hex}",
            )
        except ReservationConflict:
            return "NO_INVENTORY"
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(attempt, [1, 2]))

    successes = [result for result in results if isinstance(result, dict)]
    failures = [result for result in results if result == "NO_INVENTORY"]
    assert len(successes) == 1
    assert len(failures) == 1

    verify = SessionLocal()
    try:
        occupancy_count = verify.execute(
            select(func.count(BerthOccupancy.occupancy_id)).where(
                BerthOccupancy.run_berth_id == scenario["berth_id"]
            )
        ).scalar_one()
        assert occupancy_count == 1
    finally:
        verify.close()



def test_cancellation_releases_berth_for_rebooking(postgres_scenario):
    scenario = postgres_scenario
    db = SessionLocal()
    try:
        first = create_booking(
            db,
            scenario["run_id"],
            payload(scenario["source_code"], scenario["destination_code"], "Original Passenger"),
            f"cancel-first-{uuid4().hex}",
        )
        passenger_id = first["passengers"][0]["passenger_id"]
        cancelled = cancel_passenger(db, first["pnr"], passenger_id)
        assert cancelled["reservation_status"] == "CANCELLED"
        assert cancelled["booking_status"] == "CANCELLED"

        replacement = create_booking(
            db,
            scenario["run_id"],
            payload(scenario["source_code"], scenario["destination_code"], "Replacement Passenger"),
            f"cancel-rebook-{uuid4().hex}",
        )
        assert replacement["passengers"][0]["berth_number"] == 1
    finally:
        db.close()



@pytest.mark.parametrize("run_status", ["BOARDING", "DEPARTED", "ARRIVED"])
def test_passenger_cancellation_is_rejected_after_scheduled_state(postgres_scenario, run_status):
    scenario = postgres_scenario
    db = SessionLocal()
    try:
        booked = create_booking(
            db,
            scenario["run_id"],
            payload(scenario["source_code"], scenario["destination_code"], "Lifecycle Guard Passenger"),
            f"cancel-guard-{run_status.lower()}-{uuid4().hex}",
        )
        passenger_id = booked["passengers"][0]["passenger_id"]

        run = db.get(TrainRun, scenario["run_id"])
        run.run_status = run_status
        db.commit()

        with pytest.raises(CancellationNotAllowed):
            cancel_passenger(
                db,
                booked["pnr"],
                passenger_id,
                booked["booking_reference"],
            )
    finally:
        db.close()

    verify = SessionLocal()
    try:
        booking = verify.execute(
            select(Booking).where(Booking.pnr == booked["pnr"])
        ).scalar_one()
        passenger = verify.execute(
            select(BookingPassenger).where(BookingPassenger.passenger_id == passenger_id)
        ).scalar_one()
        reservation = verify.execute(
            select(Reservation).where(Reservation.passenger_id == passenger_id)
        ).scalar_one()
        occupancy_count = verify.execute(
            select(func.count(BerthOccupancy.occupancy_id)).where(
                BerthOccupancy.reservation_id == reservation.reservation_id
            )
        ).scalar_one()

        assert booking.booking_status == "CONFIRMED"
        assert passenger.passenger_status == "CONFIRMED"
        assert reservation.reservation_status == "CONFIRMED"
        assert occupancy_count == 1
    finally:
        verify.close()


def test_repeated_cancellation_is_idempotent_after_run_starts(postgres_scenario):
    scenario = postgres_scenario
    db = SessionLocal()
    try:
        booked = create_booking(
            db,
            scenario["run_id"],
            payload(scenario["source_code"], scenario["destination_code"], "Idempotent Cancellation Passenger"),
            f"cancel-repeat-{uuid4().hex}",
        )
        passenger_id = booked["passengers"][0]["passenger_id"]

        first = cancel_passenger(db, booked["pnr"], passenger_id, booked["booking_reference"])
        assert first["reservation_status"] == "CANCELLED"
        assert first["booking_status"] == "CANCELLED"

        run = db.get(TrainRun, scenario["run_id"])
        run.run_status = "BOARDING"
        db.commit()

        repeated = cancel_passenger(db, booked["pnr"], passenger_id, booked["booking_reference"])
        assert repeated["reservation_status"] == "CANCELLED"
        assert repeated["booking_status"] == "CANCELLED"
    finally:
        db.close()

    verify = SessionLocal()
    try:
        occupancy_count = verify.execute(
            select(func.count(BerthOccupancy.occupancy_id)).where(
                BerthOccupancy.run_berth_id == scenario["berth_id"]
            )
        ).scalar_one()
        assert occupancy_count == 0
    finally:
        verify.close()


def test_cancellation_serializes_with_run_transition(postgres_scenario):
    scenario = postgres_scenario
    setup = SessionLocal()
    try:
        booked = create_booking(
            setup,
            scenario["run_id"],
            payload(scenario["source_code"], scenario["destination_code"], "Concurrent Lifecycle Passenger"),
            f"cancel-transition-race-{uuid4().hex}",
        )
    finally:
        setup.close()

    barrier = Barrier(2)

    def cancel():
        db = SessionLocal()
        try:
            barrier.wait(timeout=10)
            cancel_passenger(
                db,
                booked["pnr"],
                booked["passengers"][0]["passenger_id"],
                booked["booking_reference"],
            )
            return "CANCELLED"
        except CancellationNotAllowed:
            return "REJECTED"
        finally:
            db.close()

    def advance_run():
        db = SessionLocal()
        try:
            barrier.wait(timeout=10)
            with db.begin():
                run = db.execute(
                    select(TrainRun)
                    .where(TrainRun.run_id == scenario["run_id"])
                    .with_for_update()
                ).scalar_one()
                run.run_status = "BOARDING"
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        cancellation = executor.submit(cancel)
        transition = executor.submit(advance_run)
        outcome = cancellation.result(timeout=20)
        transition.result(timeout=20)

    verify = SessionLocal()
    try:
        run = verify.get(TrainRun, scenario["run_id"])
        booking = verify.execute(
            select(Booking).where(Booking.pnr == booked["pnr"])
        ).scalar_one()
        passenger = verify.execute(
            select(BookingPassenger).where(
                BookingPassenger.passenger_id == booked["passengers"][0]["passenger_id"]
            )
        ).scalar_one()
        reservation = verify.execute(
            select(Reservation).where(
                Reservation.passenger_id == booked["passengers"][0]["passenger_id"]
            )
        ).scalar_one()
        occupancy_count = verify.execute(
            select(func.count(BerthOccupancy.occupancy_id)).where(
                BerthOccupancy.reservation_id == reservation.reservation_id
            )
        ).scalar_one()

        assert run.run_status == "BOARDING"
        if outcome == "CANCELLED":
            assert booking.booking_status == "CANCELLED"
            assert passenger.passenger_status == "CANCELLED"
            assert reservation.reservation_status == "CANCELLED"
            assert occupancy_count == 0
        else:
            assert outcome == "REJECTED"
            assert booking.booking_status == "CONFIRMED"
            assert passenger.passenger_status == "CONFIRMED"
            assert reservation.reservation_status == "CONFIRMED"
            assert occupancy_count == 1
    finally:
        verify.close()

def test_postgres_exclusion_constraint_rejects_overlapping_occupancy(postgres_scenario):
    scenario = postgres_scenario
    db = SessionLocal()
    try:
        booking_result = create_booking(
            db,
            scenario["run_id"],
            payload(scenario["source_code"], scenario["destination_code"], "Constraint Passenger"),
            f"constraint-{uuid4().hex}",
        )
        booking = db.execute(
            select(Booking).where(Booking.pnr == booking_result["pnr"])
        ).scalar_one()
        extra_passenger = BookingPassenger(
            booking_id=booking.booking_id,
            passenger_name="Direct Constraint Probe",
            age=30,
            passenger_status="CONFIRMED",
        )
        db.add(extra_passenger)
        db.flush()
        extra_reservation = Reservation(
            passenger_id=extra_passenger.passenger_id,
            run_berth_id=scenario["berth_id"],
            reservation_status="CONFIRMED",
            from_sequence=1,
            to_sequence=3,
        )
        db.add(extra_reservation)
        db.flush()

        with pytest.raises(IntegrityError):
            with db.begin_nested():
                db.add(
                    BerthOccupancy(
                        reservation_id=extra_reservation.reservation_id,
                        run_berth_id=scenario["berth_id"],
                        segment=Range(1, 3, bounds="[)"),
                    )
                )
                db.flush()
    finally:
        db.close()



def test_legacy_booking_reference_is_upgraded_once(postgres_scenario):
    scenario = postgres_scenario
    db = SessionLocal()
    try:
        created = create_booking(
            db,
            scenario["run_id"],
            payload(scenario["source_code"], scenario["destination_code"]),
            f"legacy-{uuid4().hex}",
        )
        booking = db.execute(select(Booking).where(Booking.pnr == created["pnr"])).scalar_one()
        legacy_reference = "RPRS-" + uuid4().hex[:10].upper()
        booking.booking_reference_hash = booking_reference_digest("RPRS-" + uuid4().hex.upper())
        booking.legacy_booking_reference_hash = legacy_booking_reference_digest(legacy_reference)
        db.commit()
        db.refresh(booking)

        upgraded = authenticate_booking_reference(db, booking, legacy_reference)
        assert upgraded
        assert upgraded.startswith("RPRS-")
        assert len(upgraded) == 37
        assert upgraded != legacy_reference
        assert booking.legacy_booking_reference_hash is not None

        # A lost response must not consume the legacy verifier; retries return
        # the same upgraded credential instead of locking out the passenger.
        assert authenticate_booking_reference(db, booking, legacy_reference) == upgraded
        # First use of the replacement retires the legacy credential for good.
        assert authenticate_booking_reference(db, booking, upgraded) == upgraded
        db.refresh(booking)
        assert booking.legacy_booking_reference_hash is None
        assert authenticate_booking_reference(db, booking, legacy_reference) is None
        events = db.execute(
            select(BookingEvent).where(BookingEvent.booking_id == booking.booking_id)
        ).scalars().all()
        assert [event.event_type for event in events] == ["BOOKING_CONFIRMED"]
        assert "passenger_name" not in events[0].details
    finally:
        db.close()


def test_booking_and_cancellation_events_commit_with_business_changes(postgres_scenario):
    scenario = postgres_scenario
    db = SessionLocal()
    try:
        created = create_booking(
            db,
            scenario["run_id"],
            payload(scenario["source_code"], scenario["destination_code"]),
            f"events-{uuid4().hex}",
        )
        booking = db.execute(select(Booking).where(Booking.pnr == created["pnr"])).scalar_one()
        passenger = db.execute(
            select(BookingPassenger).where(BookingPassenger.booking_id == booking.booking_id)
        ).scalar_one()
        booking_events = db.execute(
            select(BookingEvent).where(BookingEvent.booking_id == booking.booking_id)
        ).scalars().all()
        assert [event.event_type for event in booking_events] == ["BOOKING_CONFIRMED"]
        db.commit()  # End the read transaction before cancel_passenger opens its transaction.

        cancelled = cancel_passenger(db, booking.pnr, passenger.passenger_id)
        assert cancelled["booking_status"] == "CANCELLED"
        assert cancelled["booking_reference"] == ""
        event_types = db.execute(
            select(BookingEvent.event_type)
            .where(BookingEvent.booking_id == booking.booking_id)
            .order_by(BookingEvent.event_id)
        ).scalars().all()
        assert event_types == ["BOOKING_CONFIRMED", "PASSENGER_CANCELLED", "BOOKING_CANCELLED"]
    finally:
        db.close()



def test_admin_cancelling_train_run_records_booking_event(postgres_scenario):
    scenario = postgres_scenario
    db = SessionLocal()
    admin = AdminUser(
        username=f"audit-{uuid4().hex[:12]}",
        password_hash="not-used-by-direct-service-test",
        role="ADMIN",
        is_active=True,
    )
    try:
        booked = create_booking(
            db,
            scenario["run_id"],
            payload(scenario["source_code"], scenario["destination_code"], "Run Cancellation Passenger"),
            f"admin-run-cancel-{uuid4().hex}",
        )
        db.add(admin)
        db.flush()

        result = transition_run_status(
            scenario["run_id"],
            RunStatusUpdate(run_status="CANCELLED"),
            db,
            admin,
        )
        assert result["run_status"] == "CANCELLED"
        assert result["bookings_cancelled"] == 1
        assert result["passengers_affected"] == booked["passenger_count"]
        assert result["occupancy_released"] >= 1
        assert booked["run_id"] == scenario["run_id"]

        booking = db.execute(select(Booking).where(Booking.pnr == booked["pnr"])).scalar_one()
        assert booking.booking_status == "CANCELLED"
        event = db.execute(
            select(BookingEvent).where(
                BookingEvent.booking_id == booking.booking_id,
                BookingEvent.event_type == "BOOKING_CANCELLED",
                BookingEvent.actor_type == "ADMIN",
            )
        ).scalar_one()
        assert event.details == {"reason": "train_run_cancelled", "run_id": scenario["run_id"]}
        assert event.request_id is None
    finally:
        if admin.user_id:
            db.execute(delete(AuditLog).where(AuditLog.actor_user_id == admin.user_id))
            db.delete(admin)
            db.commit()
        db.close()
