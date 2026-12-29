import hashlib
import json
import secrets

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.entities import (
    BookingEvent,
    BerthOccupancy,
    Booking,
    BookingPassenger,
    Reservation,
    RunBerth,
    RunCoach,
    RunStop,
    Station,
    Train,
    TrainRun,
)
from app.schemas import BookingCreate
from app.observability import request_id_context
from app.security import legacy_booking_reference_digest


class ReservationConflict(Exception):
    """A valid request could not be allocated from current inventory."""


class IdempotencyConflict(Exception):
    """An idempotency key was reused for a different request payload."""


class InvalidJourney(Exception):
    """The requested run or station sequence is invalid."""


class CancellationNotAllowed(Exception):
    """The reservation cannot be cancelled in the run's current lifecycle state."""


def _request_hash(payload: BookingCreate, run_id: int) -> str:
    # The run_id is part of the identity of a reservation request. Omitting it
    # could incorrectly replay a previous booking on a different train date.
    canonical_payload = {"run_id": run_id, "booking": payload.model_dump(mode="json")}
    canonical = json.dumps(canonical_payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _new_pnr() -> str:
    return str(secrets.randbelow(9_000_000_000) + 1_000_000_000)


def _new_booking_reference() -> str:
    return "RPRS-" + secrets.token_hex(16).upper()


def authorize_booking_reference(booking: Booking, supplied_reference: str) -> bool:
    """Authorize a current reference or consume its one-time legacy upgrade verifier.

    Callers changing a legacy reference must persist the mutated booking in the
    same transaction as their operation. Cancellation calls this while holding
    the booking row lock.
    """
    if secrets.compare_digest(booking.booking_reference, supplied_reference):
        return True
    if not booking.legacy_booking_reference_hash:
        return False
    candidate = legacy_booking_reference_digest(supplied_reference)
    if not secrets.compare_digest(booking.legacy_booking_reference_hash, candidate):
        return False
    booking.booking_reference = _new_booking_reference()
    booking.legacy_booking_reference_hash = None
    return True


def authenticate_booking_reference(db: Session, booking: Booking, supplied_reference: str) -> bool:
    """Verify a passenger credential, atomically upgrading a legacy reference."""
    if secrets.compare_digest(booking.booking_reference, supplied_reference):
        return True
    if not booking.legacy_booking_reference_hash:
        return False
    candidate = legacy_booking_reference_digest(supplied_reference)
    if not secrets.compare_digest(booking.legacy_booking_reference_hash, candidate):
        return False
    replacement = _new_booking_reference()
    changed = db.execute(
        update(Booking)
        .where(
            Booking.booking_id == booking.booking_id,
            Booking.legacy_booking_reference_hash == candidate,
        )
        .values(
            booking_reference=replacement,
            legacy_booking_reference_hash=None,
        )
    ).rowcount
    if changed != 1:
        db.rollback()
        db.refresh(booking)
        return False
    db.commit()
    db.refresh(booking)
    return True


def bookings_for_reference(db: Session, supplied_reference: str) -> list[Booking]:
    current = db.execute(
        select(Booking).where(Booking.booking_reference == supplied_reference)
    ).scalars().all()
    if current:
        return current
    candidate = legacy_booking_reference_digest(supplied_reference)
    legacy = db.execute(
        select(Booking).where(Booking.legacy_booking_reference_hash == candidate)
    ).scalar_one_or_none()
    if legacy is None or not authenticate_booking_reference(db, legacy, supplied_reference):
        return []
    return [legacy]


def _passenger_result(db: Session, passenger: BookingPassenger) -> dict:
    reservation = db.execute(
        select(Reservation).where(Reservation.passenger_id == passenger.passenger_id)
    ).scalar_one_or_none()
    coach_number = berth_number = berth_type = None
    if reservation and reservation.run_berth_id:
        row = db.execute(
            select(RunCoach.coach_number, RunBerth.berth_number, RunBerth.berth_type)
            .join(RunBerth, RunBerth.run_coach_id == RunCoach.run_coach_id)
            .where(RunBerth.run_berth_id == reservation.run_berth_id)
        ).one_or_none()
        if row:
            coach_number, berth_number, berth_type = row
    return {
        "passenger_id": passenger.passenger_id,
        "passenger_name": passenger.passenger_name,
        "age": passenger.age,
        "gender": passenger.gender,
        "preference": passenger.preference,
        "status": reservation.reservation_status if reservation else passenger.passenger_status,
        "coach_number": coach_number,
        "berth_number": berth_number,
        "berth_type": berth_type,
    }


def booking_result(db: Session, booking: Booking) -> dict:
    passengers = db.execute(
        select(BookingPassenger)
        .where(BookingPassenger.booking_id == booking.booking_id)
        .order_by(BookingPassenger.passenger_id)
    ).scalars().all()
    ticket = db.execute(
        select(Train.train_number, Train.train_name, TrainRun.journey_date,
               Station.station_code.label("source_code"), Station.station_name.label("source_name"))
        .join(TrainRun, TrainRun.train_id == Train.train_id)
        .join(Station, Station.station_id == booking.source_station_id)
        .where(TrainRun.run_id == booking.run_id)
    ).one()
    source_schedule = db.execute(
        select(RunStop.departure_time)
        .where(
            RunStop.run_id == booking.run_id,
            RunStop.station_id == booking.source_station_id,
        )
    ).scalar_one_or_none()
    destination_schedule = db.execute(
        select(RunStop.arrival_time)
        .where(
            RunStop.run_id == booking.run_id,
            RunStop.station_id == booking.destination_station_id,
        )
    ).scalar_one_or_none()
    destination = db.execute(select(Station.station_code, Station.station_name).where(Station.station_id == booking.destination_station_id)).one()
    return {
        "pnr": booking.pnr, "booking_reference": booking.booking_reference,
        "status": booking.booking_status, "passenger_count": len(passengers),
        "ticket": {
            "train_number": ticket.train_number, "train_name": ticket.train_name,
            "journey_date": ticket.journey_date, "source_code": ticket.source_code,
            "source_name": ticket.source_name, "destination_code": destination.station_code,
            "destination_name": destination.station_name,
            "source_departure_time": source_schedule,
            "destination_arrival_time": destination_schedule,
            "class_code": booking.class_code,
            "total_fare": str(booking.total_fare), "booked_at": booking.created_at,
        },
        "passengers": [_passenger_result(db, passenger) for passenger in passengers],
    }


def create_booking(db: Session, run_id: int, payload: BookingCreate, idempotency_key: str) -> dict:
    if not idempotency_key or len(idempotency_key) > 100:
        raise InvalidJourney("A valid Idempotency-Key header (1–100 characters) is required.")

    digest = _request_hash(payload, run_id)
    try:
        with db.begin():
            existing = db.execute(
                select(Booking).where(Booking.idempotency_key == idempotency_key)
            ).scalar_one_or_none()
            if existing:
                if existing.request_hash != digest:
                    raise IdempotencyConflict(
                        "Idempotency key was already used with a different request."
                    )
                return booking_result(db, existing)

            run = db.execute(
                select(TrainRun).where(TrainRun.run_id == run_id).with_for_update()
            ).scalar_one_or_none()
            if not run or run.run_status != "SCHEDULED":
                raise InvalidJourney("Train run does not exist or is not open for booking.")

            source = db.execute(
                select(RunStop)
                .join(Station, Station.station_id == RunStop.station_id)
                .where(
                    RunStop.run_id == run_id,
                    Station.station_code == payload.source_code,
                )
            ).scalar_one_or_none()
            destination = db.execute(
                select(RunStop)
                .join(Station, Station.station_id == RunStop.station_id)
                .where(
                    RunStop.run_id == run_id,
                    Station.station_code == payload.destination_code,
                )
            ).scalar_one_or_none()
            if not source or not destination or source.stop_sequence >= destination.stop_sequence:
                raise InvalidJourney(
                    "Source and destination must be valid stops in forward route order."
                )

            booking = Booking(
                pnr=_new_pnr(),
                booking_reference=_new_booking_reference(),
                idempotency_key=idempotency_key,
                request_hash=digest,
                run_id=run_id,
                source_station_id=source.station_id,
                destination_station_id=destination.station_id,
                source_sequence=source.stop_sequence,
                destination_sequence=destination.stop_sequence,
                class_code=payload.class_code,
                booking_status="CONFIRMED",
                total_fare=0,
            )
            db.add(booking)
            db.flush()

            for passenger_input in payload.passengers:
                passenger = BookingPassenger(
                    booking_id=booking.booking_id,
                    passenger_name=passenger_input.name.strip(),
                    age=passenger_input.age,
                    gender=passenger_input.gender,
                    preference=passenger_input.preference,
                    passenger_status="CONFIRMED",
                )
                db.add(passenger)
                db.flush()

                candidates = db.execute(
                    select(RunBerth.run_berth_id, RunBerth.berth_type)
                    .join(RunCoach, RunCoach.run_coach_id == RunBerth.run_coach_id)
                    .where(RunCoach.run_id == run_id, RunCoach.class_code == payload.class_code)
                    .order_by(RunBerth.run_berth_id)
                ).all()
                preferred_type = passenger_input.preference
                if preferred_type and preferred_type != "ANY":
                    candidates = sorted(candidates, key=lambda row: (row.berth_type != preferred_type, row.run_berth_id))

                allocated = False
                requested_segment = Range(
                    source.stop_sequence, destination.stop_sequence, bounds="[)"
                )
                for candidate in candidates:
                    berth_id = candidate.run_berth_id
                    # Preferred berth types are attempted first; fallback is any free
                    # berth in the requested class, so preference is not guaranteed.
                    # Lock the physical berth row. This serializes allocation attempts
                    # across separate API workers and app instances.
                    locked_berth = db.execute(
                        select(RunBerth)
                        .where(RunBerth.run_berth_id == berth_id)
                        .with_for_update()
                    ).scalar_one_or_none()
                    if not locked_berth:
                        continue

                    conflict = db.execute(
                        select(BerthOccupancy.occupancy_id)
                        .where(
                            BerthOccupancy.run_berth_id == berth_id,
                            BerthOccupancy.segment.op("&&")(requested_segment),
                        )
                        .limit(1)
                    ).first()
                    if conflict:
                        continue

                    reservation = Reservation(
                        passenger_id=passenger.passenger_id,
                        run_berth_id=berth_id,
                        reservation_status="CONFIRMED",
                        from_sequence=source.stop_sequence,
                        to_sequence=destination.stop_sequence,
                    )
                    db.add(reservation)
                    db.flush()
                    db.add(
                        BerthOccupancy(
                            reservation_id=reservation.reservation_id,
                            run_berth_id=berth_id,
                            segment=requested_segment,
                        )
                    )
                    db.flush()
                    allocated = True
                    break

                if not allocated:
                    raise ReservationConflict(
                        f"No confirmed {payload.class_code} berth is available "
                        f"for passenger {passenger.passenger_name}."
                    )

            db.add(BookingEvent(
                booking_id=booking.booking_id,
                event_type="BOOKING_CONFIRMED",
                actor_type="PASSENGER",
                request_id=request_id_context.get() if request_id_context.get() != "-" else None,
                details={"passenger_count": len(payload.passengers), "class_code": payload.class_code},
            ))
            db.flush()
            return booking_result(db, booking)
    except IntegrityError as exc:
        db.rollback()
        # Concurrent requests can race on the unique idempotency constraint.
        existing = db.execute(
            select(Booking).where(Booking.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if existing:
            if existing.request_hash != digest:
                raise IdempotencyConflict(
                    "Idempotency key was already used with a different request."
                ) from exc
            return booking_result(db, existing)
        raise ReservationConflict(
            "Inventory changed during allocation. Retry using the same idempotency key."
        ) from exc


def cancel_passenger(db: Session, pnr: str, passenger_id: int, booking_reference: str | None = None) -> dict:
    with db.begin():
        # Read the run identity without locking the booking. Run-level operations
        # (booking, run transitions and cancellations) all lock TrainRun first.
        # Taking the Booking lock before TrainRun here would allow a deadlock with
        # an admin run transition that already holds TrainRun and updates bookings.
        booking_run_id = db.execute(
            select(Booking.run_id).where(Booking.pnr == pnr)
        ).scalar_one_or_none()
        if booking_run_id is None:
            raise InvalidJourney("PNR not found.")

        run = db.execute(
            select(TrainRun)
            .where(TrainRun.run_id == booking_run_id)
            .with_for_update()
        ).scalar_one_or_none()
        if run is None:
            raise InvalidJourney("Train run not found.")

        booking = db.execute(
            select(Booking).where(Booking.pnr == pnr).with_for_update()
        ).scalar_one_or_none()
        if booking is None or booking.run_id != run.run_id:
            raise InvalidJourney("PNR not found.")

        if booking_reference is not None and not authorize_booking_reference(booking, booking_reference):
            raise InvalidJourney("Booking reference does not authorize this cancellation.")

        passenger = db.execute(
            select(BookingPassenger)
            .where(
                BookingPassenger.booking_id == booking.booking_id,
                BookingPassenger.passenger_id == passenger_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if not passenger:
            raise InvalidJourney("Passenger does not belong to this PNR.")

        reservation = db.execute(
            select(Reservation)
            .where(Reservation.passenger_id == passenger_id)
            .with_for_update()
        ).scalar_one_or_none()
        if not reservation:
            raise InvalidJourney("Reservation record not found.")

        # Retrying an already completed cancellation is a no-op. This check
        # intentionally precedes the run-state guard: a duplicate request must
        # remain idempotent even if the train has since started boarding.
        if reservation.reservation_status == "CANCELLED":
            return {
                "pnr": pnr,
                "passenger_id": passenger_id,
                "reservation_status": "CANCELLED",
                "booking_status": booking.booking_status,
                "booking_reference": booking.booking_reference,
            }

        if run.run_status != "SCHEDULED":
            raise CancellationNotAllowed(
                "Passenger cancellation is permitted only while the run is SCHEDULED."
            )
        if reservation.reservation_status != "CONFIRMED":
            raise CancellationNotAllowed(
                "Only confirmed reservations can be cancelled in this prototype."
            )

        # Occupancy and reservation state are changed in the same transaction.
        # The TrainRun lock serializes this release with both new allocations and
        # admin run-state transitions.
        db.execute(
            delete(BerthOccupancy).where(
                BerthOccupancy.reservation_id == reservation.reservation_id
            )
        )
        reservation.reservation_status = "CANCELLED"
        passenger.passenger_status = "CANCELLED"
        # SessionLocal disables autoflush; persist the state change before querying
        # for remaining confirmed passengers, otherwise the last cancellation can
        # be incorrectly reported as PARTIALLY_CANCELLED.
        db.flush()

        remaining = db.execute(
            select(Reservation.reservation_id)
            .join(
                BookingPassenger,
                BookingPassenger.passenger_id == Reservation.passenger_id,
            )
            .where(
                BookingPassenger.booking_id == booking.booking_id,
                Reservation.reservation_status == "CONFIRMED",
            )
            .limit(1)
        ).first()
        booking.booking_status = "PARTIALLY_CANCELLED" if remaining else "CANCELLED"
        request_id = request_id_context.get()
        db.add(BookingEvent(
            booking_id=booking.booking_id,
            event_type="PASSENGER_CANCELLED",
            actor_type="PASSENGER",
            request_id=request_id if request_id != "-" else None,
            details={"passenger_id": passenger_id, "booking_status": booking.booking_status},
        ))
        if booking.booking_status == "CANCELLED":
            db.add(BookingEvent(
                booking_id=booking.booking_id,
                event_type="BOOKING_CANCELLED",
                actor_type="PASSENGER",
                request_id=request_id if request_id != "-" else None,
                details={"reason": "all_passengers_cancelled"},
            ))
        db.flush()
        return {
            "pnr": pnr,
            "passenger_id": passenger_id,
            "reservation_status": reservation.reservation_status,
            "booking_status": booking.booking_status,
            "booking_reference": booking.booking_reference,
        }
