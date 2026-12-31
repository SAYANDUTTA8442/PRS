import hashlib
import json
import secrets
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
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
from app.security import (
    booking_reference_digest, derive_booking_reference, legacy_booking_reference_digest,
)


INDIA_TZ = ZoneInfo('Asia/Kolkata')


class ReservationConflict(Exception):
    """A valid request could not be allocated from current inventory."""


class IdempotencyConflict(Exception):
    """An idempotency key was reused for a different request payload."""


class InvalidJourney(Exception):
    """The requested run or station sequence is invalid."""


class DeparturePassed(InvalidJourney):
    """The requested source station has already departed."""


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


class ReferenceUnavailable(Exception):
    """The booking exists, but its reference can no longer be re-issued."""

    def __init__(self, pnr: str):
        super().__init__(f"This request already created PNR {pnr}. Use the booking reference you saved.")
        self.pnr = pnr


def authorize_booking_reference(booking: Booking, supplied_reference: str) -> str | None:
    """Check a credential; return the reference the passenger should use, or None.

    Presenting a legacy reference switches the booking to a derived replacement, so
    a retry returns the same value. Using the current reference retires the legacy
    one. Callers must commit the mutated booking.
    """
    if secrets.compare_digest(booking.booking_reference_hash,
                              booking_reference_digest(supplied_reference)):
        booking.legacy_booking_reference_hash = None
        return supplied_reference
    if not booking.legacy_booking_reference_hash or not secrets.compare_digest(
            booking.legacy_booking_reference_hash,
            legacy_booking_reference_digest(supplied_reference)):
        return None
    replacement = derive_booking_reference(booking.idempotency_key, booking.request_hash)
    booking.booking_reference_hash = booking_reference_digest(replacement)
    return replacement


def authenticate_booking_reference(db: Session, booking: Booking, supplied_reference: str) -> str | None:
    """Verify a passenger credential and persist any legacy upgrade."""
    reference = authorize_booking_reference(booking, supplied_reference)
    if reference is not None and db.is_modified(booking):
        db.commit()
    return reference


def bookings_for_reference(db: Session, supplied_reference: str) -> list[tuple[Booking, str]]:
    booking = db.execute(select(Booking).where(
        Booking.booking_reference_hash == booking_reference_digest(supplied_reference)
    )).scalar_one_or_none() or db.execute(select(Booking).where(
        Booking.legacy_booking_reference_hash == legacy_booking_reference_digest(supplied_reference)
    )).scalar_one_or_none()
    if booking is None:
        return []
    reference = authenticate_booking_reference(db, booking, supplied_reference)
    return [(booking, reference)] if reference else []


def _replay_result(db: Session, booking: Booking) -> dict:
    reference = derive_booking_reference(booking.idempotency_key, booking.request_hash)
    if booking.booking_reference_hash != booking_reference_digest(reference):
        # Issued before references were hashed, or since replaced.
        raise ReferenceUnavailable(booking.pnr)
    return booking_result(db, booking, reference)


def _passenger_result(db: Session, passenger: BookingPassenger) -> dict:
    reservation = db.execute(
        select(Reservation).where(Reservation.passenger_id == passenger.passenger_id)
    ).scalar_one_or_none()
    coach_number = berth_number = berth_type = None
    if reservation and reservation.reservation_status == "CONFIRMED" and reservation.run_berth_id:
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


def booking_result(db: Session, booking: Booking, reference: str) -> dict:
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
        "pnr": booking.pnr, "booking_reference": reference,
        "status": booking.booking_status, "run_id": booking.run_id, "passenger_count": len(passengers),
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


def create_booking(db: Session, run_id: int, payload: BookingCreate, idempotency_key: str,
                   pnr_attempts: int = 5) -> dict:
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
                return _replay_result(db, existing)

            run = db.execute(
                select(TrainRun).join(Train, Train.train_id == TrainRun.train_id)
                .where(TrainRun.run_id == run_id, Train.is_active.is_(True))
                .with_for_update(of=TrainRun)
            ).scalar_one_or_none()
            # The original request may have committed while this retry waited for
            # the run lock. Replay it rather than rejecting on newer run state.
            existing = db.execute(
                select(Booking).where(Booking.idempotency_key == idempotency_key)
            ).scalar_one_or_none()
            if existing:
                if existing.request_hash != digest:
                    raise IdempotencyConflict(
                        "Idempotency key was already used with a different request."
                    )
                return _replay_result(db, existing)
            if not run or run.run_status != "SCHEDULED":
                raise InvalidJourney("Train run does not exist or is not open for booking.")

            source = db.execute(
                select(RunStop)
                .join(Station, Station.station_id == RunStop.station_id)
                .where(
                    RunStop.run_id == run_id,
                    Station.station_code == payload.source_code,
                    Station.is_active.is_(True),
                )
            ).scalar_one_or_none()
            destination = db.execute(
                select(RunStop)
                .join(Station, Station.station_id == RunStop.station_id)
                .where(
                    RunStop.run_id == run_id,
                    Station.station_code == payload.destination_code,
                    Station.is_active.is_(True),
                )
            ).scalar_one_or_none()
            if not source or not destination or source.stop_sequence >= destination.stop_sequence:
                raise InvalidJourney(
                    "Source and destination must be valid stops in forward route order."
                )

            if source.departure_time is None or source.departure_time <= datetime.now(INDIA_TZ):
                raise DeparturePassed("The selected train has already departed from the source station.")

            booking = Booking(
                pnr=_new_pnr(),
                booking_reference_hash=booking_reference_digest(
                    derive_booking_reference(idempotency_key, digest)),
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

                preferred_type = passenger_input.preference
                requested_segment = Range(source.stop_sequence, destination.stop_sequence, bounds="[)")
                free_berth = db.execute(
                    select(RunBerth.run_berth_id)
                    .join(RunCoach, RunCoach.run_coach_id == RunBerth.run_coach_id)
                    .where(
                        RunCoach.run_id == run_id,
                        RunCoach.class_code == payload.class_code,
                        ~select(BerthOccupancy.occupancy_id).where(
                            BerthOccupancy.run_berth_id == RunBerth.run_berth_id,
                            BerthOccupancy.segment.op("&&")(requested_segment),
                        ).exists(),
                    )
                    .order_by(
                        (RunBerth.berth_type != preferred_type).asc()
                        if preferred_type and preferred_type != "ANY"
                        else RunBerth.run_berth_id.asc(),
                        RunBerth.run_berth_id.asc(),
                    )
                    .limit(1)
                    .with_for_update(of=RunBerth)
                ).scalar_one_or_none()
                allocated = False
                if free_berth is not None:
                    reservation = Reservation(
                        passenger_id=passenger.passenger_id,
                        run_berth_id=free_berth,
                        reservation_status="CONFIRMED",
                        from_sequence=source.stop_sequence,
                        to_sequence=destination.stop_sequence,
                    )
                    db.add(reservation)
                    db.flush()
                    db.add(BerthOccupancy(
                        reservation_id=reservation.reservation_id,
                        run_berth_id=free_berth,
                        segment=requested_segment,
                    ))
                    db.flush()
                    allocated = True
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
            return booking_result(db, booking, derive_booking_reference(idempotency_key, digest))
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
            return _replay_result(db, existing)
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None) or ""
        if "pnr" in constraint:
            # A random PNR was already taken; this says nothing about inventory.
            db.rollback()
            if pnr_attempts <= 1:
                raise
            return create_booking(db, run_id, payload, idempotency_key, pnr_attempts - 1)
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

        issued_reference = ""  # internal callers present no credential
        if booking_reference is not None:
            issued_reference = authorize_booking_reference(booking, booking_reference)
            if issued_reference is None:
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
                "booking_reference": issued_reference,
            }

        if run.run_status != "SCHEDULED":
            raise CancellationNotAllowed(
                "Passenger cancellation is permitted only while the run is SCHEDULED."
            )
        if reservation.reservation_status != "CONFIRMED":
            raise CancellationNotAllowed(
                "Only confirmed reservations can be cancelled in this prototype."
            )
        departure = db.execute(
            select(RunStop.departure_time).where(
                RunStop.run_id == booking.run_id,
                RunStop.station_id == booking.source_station_id,
            )
        ).scalar_one_or_none()
        if departure is not None and departure <= datetime.now(INDIA_TZ):
            raise CancellationNotAllowed(
                "The train has already departed from your boarding station."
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
            "booking_reference": issued_reference,
        }
