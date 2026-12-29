from datetime import date, datetime, time, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.core.database import SessionLocal
from app.main import app
from app.models.entities import (
    BerthOccupancy, Booking, BookingEvent, BookingPassenger, Reservation, RunBerth,
    RunCoach, RunStop, Station, Train, TrainRun,
)
from app.schemas import BookingCreate
from app.services.reservation_service import create_booking


def test_train_search_and_coach_wise_segment_availability():
    token = uuid4().hex[:8].upper()
    journey_date = date.today() + timedelta(days=35)
    ist = timezone(timedelta(hours=5, minutes=30))
    db = SessionLocal()
    train_ids = []
    run_ids = []
    station_ids = []
    booking_ids = []
    try:
        stations = [
            Station(station_code=f"Q{token}{i}", station_name=f"Query Station {i}", city="Test", state="Bihar")
            for i in range(1, 4)
        ]
        scheduled_train = Train(train_number=f"Q{token}1", train_name="Search Test Express", train_type="TEST")
        boarding_train = Train(train_number=f"Q{token}2", train_name="Non Scheduled Test", train_type="TEST")
        db.add_all([*stations, scheduled_train, boarding_train])
        db.flush()
        station_ids = [station.station_id for station in stations]
        train_ids = [scheduled_train.train_id, boarding_train.train_id]

        scheduled_run = TrainRun(train_id=scheduled_train.train_id, journey_date=journey_date, run_status="SCHEDULED")
        boarding_run = TrainRun(train_id=boarding_train.train_id, journey_date=journey_date, run_status="BOARDING")
        db.add_all([scheduled_run, boarding_run])
        db.flush()
        run_ids = [scheduled_run.run_id, boarding_run.run_id]
        stop_rows = []
        for run in [scheduled_run, boarding_run]:
            for index, station in enumerate(stations, start=1):
                departure = datetime.combine(journey_date, time(8 + index - 1, 0), tzinfo=ist) if index < 3 else None
                arrival = datetime.combine(journey_date, time(8 + index - 1, 30), tzinfo=ist) if index > 1 else None
                stop_rows.append(RunStop(
                    run_id=run.run_id,
                    station_id=station.station_id,
                    stop_sequence=index,
                    arrival_time=arrival,
                    departure_time=departure,
                ))
        db.add_all(stop_rows)

        coach_one = RunCoach(run_id=scheduled_run.run_id, coach_number="S1", class_code="SL")
        coach_two = RunCoach(run_id=scheduled_run.run_id, coach_number="S2", class_code="SL")
        coach_three = RunCoach(run_id=scheduled_run.run_id, coach_number="B1", class_code="3A")
        db.add_all([coach_one, coach_two, coach_three])
        db.flush()
        db.add_all([
            RunBerth(run_coach_id=coach_one.run_coach_id, berth_number=1, berth_type="LB"),
            RunBerth(run_coach_id=coach_one.run_coach_id, berth_number=2, berth_type="UB"),
            RunBerth(run_coach_id=coach_two.run_coach_id, berth_number=1, berth_type="LB"),
            RunBerth(run_coach_id=coach_three.run_coach_id, berth_number=1, berth_type="LB"),
        ])
        db.commit()

        booked = create_booking(
            db,
            scheduled_run.run_id,
            BookingCreate(
                source_code=stations[0].station_code,
                destination_code=stations[2].station_code,
                class_code="SL",
                passengers=[{"name": "Availability Probe", "age": 28}],
            ),
            f"availability-{token}",
        )
        booking_ids = db.execute(
            select(Booking.booking_id).where(Booking.pnr == booked["pnr"])
        ).scalars().all()
    finally:
        db.close()

    client = TestClient(app)
    try:
        search = client.get(
            "/api/v1/trains/search",
            params={
                "from_code": f"q{token}1",
                "to_code": f"q{token}3",
                "journey_date": journey_date.isoformat(),
            },
        )
        assert search.status_code == 200, search.text
        assert len(search.json()) == 1
        result = search.json()[0]
        assert result["train_number"] == f"Q{token}1"
        assert result["run_status"] == "SCHEDULED"
        assert result["departure_time"].startswith(journey_date.isoformat())
        assert result["arrival_time"].startswith(journey_date.isoformat())

        availability = client.get(
            f"/api/v1/runs/{run_ids[0]}/availability",
            params={"from_code": f"Q{token}1", "to_code": f"Q{token}3"},
        )
        assert availability.status_code == 200, availability.text
        body = availability.json()
        assert body["total_berths"] == 4
        assert body["available_berths"] == 3
        by_coach = {row["coach_number"]: row for row in body["coaches"]}
        assert by_coach["S1"] == {
            "coach_number": "S1", "class_code": "SL",
            "total_berths": 2, "available_berths": 1,
        }
        assert by_coach["S2"]["available_berths"] == 1
        assert by_coach["B1"]["available_berths"] == 1

        filtered = client.get(
            f"/api/v1/runs/{run_ids[0]}/availability",
            params={"from_code": f"Q{token}1", "to_code": f"Q{token}3", "class_code": "SL"},
        )
        assert filtered.status_code == 200
        assert filtered.json()["total_berths"] == 3
        assert len(filtered.json()["coaches"]) == 2

        invalid_segment = client.get(
            f"/api/v1/runs/{run_ids[0]}/availability",
            params={"from_code": f"Q{token}3", "to_code": f"Q{token}1"},
        )
        assert invalid_segment.status_code == 400

        not_scheduled = client.get(
            f"/api/v1/runs/{run_ids[1]}/availability",
            params={"from_code": f"Q{token}1", "to_code": f"Q{token}3"},
        )
        assert not_scheduled.status_code == 409

        same_station = client.get(
            "/api/v1/trains/search",
            params={"from_code": f"Q{token}1", "to_code": f"Q{token}1", "journey_date": journey_date.isoformat()},
        )
        assert same_station.status_code == 400
    finally:
        cleanup = SessionLocal()
        try:
            if run_ids:
                booking_rows = cleanup.execute(select(Booking).where(Booking.run_id.in_(run_ids))).scalars().all()
                booking_row_ids = [row.booking_id for row in booking_rows]
                passenger_ids = cleanup.execute(
                    select(BookingPassenger.passenger_id).where(BookingPassenger.booking_id.in_(booking_row_ids))
                ).scalars().all() if booking_row_ids else []
                reservation_ids = cleanup.execute(
                    select(Reservation.reservation_id).where(Reservation.passenger_id.in_(passenger_ids))
                ).scalars().all() if passenger_ids else []
                if reservation_ids:
                    cleanup.execute(delete(BerthOccupancy).where(BerthOccupancy.reservation_id.in_(reservation_ids)))
                    cleanup.execute(delete(Reservation).where(Reservation.reservation_id.in_(reservation_ids)))
                if passenger_ids:
                    cleanup.execute(delete(BookingPassenger).where(BookingPassenger.passenger_id.in_(passenger_ids)))
                if booking_row_ids:
                    cleanup.execute(delete(BookingEvent).where(BookingEvent.booking_id.in_(booking_row_ids)))
                    cleanup.execute(delete(Booking).where(Booking.booking_id.in_(booking_row_ids)))
                coach_ids = cleanup.execute(
                    select(RunCoach.run_coach_id).where(RunCoach.run_id.in_(run_ids))
                ).scalars().all()
                if coach_ids:
                    berth_ids = cleanup.execute(
                        select(RunBerth.run_berth_id).where(RunBerth.run_coach_id.in_(coach_ids))
                    ).scalars().all()
                    if berth_ids:
                        cleanup.execute(delete(RunBerth).where(RunBerth.run_berth_id.in_(berth_ids)))
                    cleanup.execute(delete(RunCoach).where(RunCoach.run_coach_id.in_(coach_ids)))
                cleanup.execute(delete(RunStop).where(RunStop.run_id.in_(run_ids)))
                cleanup.execute(delete(TrainRun).where(TrainRun.run_id.in_(run_ids)))
            if train_ids:
                cleanup.execute(delete(Train).where(Train.train_id.in_(train_ids)))
            if station_ids:
                cleanup.execute(delete(Station).where(Station.station_id.in_(station_ids)))
            cleanup.commit()
        finally:
            cleanup.close()
