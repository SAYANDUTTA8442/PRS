from datetime import date, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.core.config import settings
from app.core.database import SessionLocal
from app.main import app
from app.models.entities import (
    AdminUser, AuditLog, BerthOccupancy, Booking, BookingEvent, BookingPassenger,
    Reservation, RunBerth, RunCoach, RunStop, Station, Train, TrainRun, TrainStop,
)
from app.security import create_access_token, hash_password


def test_run_lifecycle_coaches_and_berth_inventory(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret_key", "test-only-secret-key-with-more-than-32-characters")
    suffix = uuid4().hex[:8].upper()
    db = SessionLocal()
    user_id = train_id = None
    station_ids = []
    run_ids = []
    booking_ids = []
    coach_ids = []
    try:
        user = AdminUser(username=f"inventory-{suffix.lower()}", password_hash=hash_password("Correct-Horse-Battery-9"), role="ADMIN")
        stations = [
            Station(station_code=f"I{suffix}{index}", station_name=f"Inventory Station {index}", city="Test", state="Bihar")
            for index in range(1, 3)
        ]
        train = Train(train_number=f"I{suffix}", train_name="Inventory Test Express", train_type="TEST")
        db.add_all([user, *stations, train])
        db.flush()
        user_id, train_id = user.user_id, train.train_id
        station_ids = [station.station_id for station in stations]
        db.commit()
    finally:
        db.close()

    client = TestClient(app)
    headers = {"Authorization": "Bearer " + create_access_token(str(user_id), "ADMIN")}
    first_date = date.today() + timedelta(days=30)
    second_date = first_date + timedelta(days=1)
    try:
        route = {"stops": [
            {"station_id": station_ids[0], "stop_sequence": 1, "departure_time": "08:00:00", "day_offset": 0},
            {"station_id": station_ids[1], "stop_sequence": 2, "arrival_time": "10:00:00", "day_offset": 0},
        ]}
        response = client.put(f"/api/v1/admin/trains/{train_id}/stops", headers=headers, json=route)
        assert response.status_code == 200, response.text

        first = client.post("/api/v1/admin/runs", headers=headers, json={"train_id": train_id, "journey_date": first_date.isoformat()})
        assert first.status_code == 201, first.text
        run_one = first.json()["run_id"]
        run_ids.append(run_one)

        coach = client.post(
            f"/api/v1/admin/runs/{run_one}/coaches",
            headers=headers,
            json={"coach_number": "S1", "class_code": "SL"},
        )
        assert coach.status_code == 201, coach.text
        coach_id = coach.json()["run_coach_id"]
        coach_ids.append(coach_id)

        layout = client.put(
            f"/api/v1/admin/coaches/{coach_id}/berths",
            headers=headers,
            json={"berth_types": ["LB", "MB", "UB", "SL", "SU"]},
        )
        assert layout.status_code == 200, layout.text
        assert layout.json()["berth_count"] == 5
        assert [b["berth_number"] for b in layout.json()["berths"]] == [1, 2, 3, 4, 5]

        invalid_layout = client.put(
            f"/api/v1/admin/coaches/{coach_id}/berths",
            headers=headers,
            json={"berth_types": ["INVALID"]},
        )
        assert invalid_layout.status_code == 422
        class_mismatch = client.put(
            f"/api/v1/admin/coaches/{coach_id}/berths",
            headers=headers,
            json={"berth_types": ["SEAT"]},
        )
        assert class_mismatch.status_code == 422

        booking = client.post(
            f"/api/v1/runs/{run_one}/bookings",
            headers={"Idempotency-Key": f"inventory-{suffix}"},
            json={
                "source_code": f"I{suffix}1",
                "destination_code": f"I{suffix}2",
                "class_code": "SL",
                "passengers": [{"name": "Inventory Test Passenger", "age": 25}],
            },
        )
        assert booking.status_code == 201, booking.text
        booking_id = booking.json()["pnr"]
        booking_reference = booking.json()["booking_reference"]

        guarded_booking = client.post(
            f"/api/v1/runs/{run_one}/bookings",
            headers={"Idempotency-Key": f"inventory-guard-{suffix}"},
            json={
                "source_code": f"I{suffix}1",
                "destination_code": f"I{suffix}2",
                "class_code": "SL",
                "passengers": [{"name": "Cancellation Guard Passenger", "age": 26}],
            },
        )
        assert guarded_booking.status_code == 201, guarded_booking.text
        guarded_pnr = guarded_booking.json()["pnr"]
        guarded_reference = guarded_booking.json()["booking_reference"]
        guarded_passenger_id = guarded_booking.json()["passengers"][0]["passenger_id"]

        locked_layout = client.put(
            f"/api/v1/admin/coaches/{coach_id}/berths",
            headers=headers,
            json={"berth_types": ["LB", "UB"]},
        )
        assert locked_layout.status_code == 409
        locked_delete = client.delete(f"/api/v1/admin/coaches/{coach_id}", headers=headers)
        assert locked_delete.status_code == 409

        boarding = client.patch(
            f"/api/v1/admin/runs/{run_one}/status",
            headers=headers,
            json={"run_status": "BOARDING"},
        )
        assert boarding.status_code == 200

        blocked_passenger_cancel = client.delete(
            f"/api/v1/bookings/{guarded_pnr}/passengers/{guarded_passenger_id}",
            headers={"X-Booking-Reference": guarded_reference},
        )
        assert blocked_passenger_cancel.status_code == 409, blocked_passenger_cancel.text
        assert blocked_passenger_cancel.json()["detail"]["code"] == "CANCELLATION_NOT_ALLOWED"

        cancelled = client.patch(
            f"/api/v1/admin/runs/{run_one}/status",
            headers=headers,
            json={"run_status": "CANCELLED"},
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["run_status"] == "CANCELLED"
        pnr = client.get(
            f"/api/v1/bookings/{booking_id}",
            headers={"X-Booking-Reference": booking_reference},
        )
        assert pnr.status_code == 200
        assert pnr.json()["status"] == "CANCELLED"
        assert pnr.json()["passengers"][0]["status"] == "CANCELLED"

        second = client.post("/api/v1/admin/runs", headers=headers, json={"train_id": train_id, "journey_date": second_date.isoformat()})
        assert second.status_code == 201, second.text
        run_two = second.json()["run_id"]
        run_ids.append(run_two)

        invalid_skip = client.patch(
            f"/api/v1/admin/runs/{run_two}/status",
            headers=headers,
            json={"run_status": "DEPARTED"},
        )
        assert invalid_skip.status_code == 409

        for target in ["BOARDING", "DEPARTED", "ARRIVED"]:
            transitioned = client.patch(
                f"/api/v1/admin/runs/{run_two}/status",
                headers=headers,
                json={"run_status": target},
            )
            assert transitioned.status_code == 200, transitioned.text
            assert transitioned.json()["run_status"] == target

        terminal = client.patch(
            f"/api/v1/admin/runs/{run_two}/status",
            headers=headers,
            json={"run_status": "CANCELLED"},
        )
        assert terminal.status_code == 409
    finally:
        cleanup = SessionLocal()
        try:
            if run_ids:
                booking_ids = cleanup.execute(select(Booking.booking_id).where(Booking.run_id.in_(run_ids))).scalars().all()
                passenger_ids = cleanup.execute(select(BookingPassenger.passenger_id).where(BookingPassenger.booking_id.in_(booking_ids))).scalars().all() if booking_ids else []
                reservation_ids_all = cleanup.execute(select(Reservation.reservation_id).where(Reservation.passenger_id.in_(passenger_ids))).scalars().all() if passenger_ids else []
                if reservation_ids_all:
                    cleanup.execute(delete(BerthOccupancy).where(BerthOccupancy.reservation_id.in_(reservation_ids_all)))
                    cleanup.execute(delete(Reservation).where(Reservation.reservation_id.in_(reservation_ids_all)))
                if passenger_ids:
                    cleanup.execute(delete(BookingPassenger).where(BookingPassenger.passenger_id.in_(passenger_ids)))
                if booking_ids:
                    cleanup.execute(delete(BookingEvent).where(BookingEvent.booking_id.in_(booking_ids)))
                    cleanup.execute(delete(Booking).where(Booking.booking_id.in_(booking_ids)))
                run_coach_ids = cleanup.execute(
                    select(RunCoach.run_coach_id).where(RunCoach.run_id.in_(run_ids))
                ).scalars().all()
                berth_ids = cleanup.execute(
                    select(RunBerth.run_berth_id).where(RunBerth.run_coach_id.in_(run_coach_ids))
                ).scalars().all() if run_coach_ids else []
                reservation_ids = cleanup.execute(
                    select(Reservation.reservation_id)
                    .join(RunBerth, RunBerth.run_berth_id == Reservation.run_berth_id)
                    .where(RunBerth.run_coach_id.in_(run_coach_ids))
                ).scalars().all() if run_coach_ids else []
                if reservation_ids:
                    cleanup.execute(delete(BerthOccupancy).where(BerthOccupancy.reservation_id.in_(reservation_ids)))
                    cleanup.execute(delete(Reservation).where(Reservation.reservation_id.in_(reservation_ids)))
                if berth_ids:
                    cleanup.execute(delete(RunBerth).where(RunBerth.run_berth_id.in_(berth_ids)))
                if run_coach_ids:
                    cleanup.execute(delete(RunCoach).where(RunCoach.run_coach_id.in_(run_coach_ids)))
                cleanup.execute(delete(RunStop).where(RunStop.run_id.in_(run_ids)))
                cleanup.execute(delete(TrainRun).where(TrainRun.run_id.in_(run_ids)))
            if train_id is not None:
                cleanup.execute(delete(TrainStop).where(TrainStop.train_id == train_id))
                cleanup.execute(delete(Train).where(Train.train_id == train_id))
            if user_id is not None:
                cleanup.execute(delete(AuditLog).where(AuditLog.actor_user_id == user_id))
                cleanup.execute(delete(AdminUser).where(AdminUser.user_id == user_id))
            if station_ids:
                cleanup.execute(delete(Station).where(Station.station_id.in_(station_ids)))
            cleanup.commit()
        finally:
            cleanup.close()
