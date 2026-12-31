import re
from datetime import date, datetime
from zoneinfo import ZoneInfo
from typing import Annotated
from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session, aliased

from app.core.database import get_db
from app.models.entities import (
    BerthOccupancy, Booking, BookingPassenger, RunBerth, RunCoach, RunStop,
    Station, Train, TrainRun,
)
from app.schemas import (
    AvailabilityResult, BookingCreate, BookingResponse, CancellationResponse,
    TrainSearchResult,
)
from app.services.reservation_service import (
    CancellationNotAllowed, DeparturePassed, IdempotencyConflict, InvalidJourney, ReservationConflict,
    authenticate_booking_reference, booking_result, bookings_for_reference, ReferenceUnavailable,
    cancel_passenger, create_booking,
)

router = APIRouter()
INDIA_TZ = ZoneInfo('Asia/Kolkata')
# A UUID (or any 32+ character random token). The server cannot prove randomness,
# so this rejects only keys that are clearly guessable.
IDEMPOTENCY_KEY_PATTERN = re.compile(r"[A-Za-z0-9_-]{32,100}")


@router.get("/trains/search", response_model=list[TrainSearchResult], tags=["Trains"])
def search_trains(
    from_code: str = Query(min_length=2, max_length=10),
    to_code: str = Query(min_length=2, max_length=10),
    journey_date: date = Query(...),
    db: Session = Depends(get_db),
):
    source_code = from_code.strip().upper()
    destination_code = to_code.strip().upper()
    if source_code == destination_code:
        raise HTTPException(status_code=400, detail={"code": "SAME_STATION", "message": "Source and destination must be different."})

    source = db.execute(
        select(Station).where(Station.station_code == source_code, Station.is_active.is_(True))
    ).scalar_one_or_none()
    destination = db.execute(
        select(Station).where(Station.station_code == destination_code, Station.is_active.is_(True))
    ).scalar_one_or_none()
    if not source or not destination:
        raise HTTPException(status_code=404, detail={"code": "STATION_NOT_FOUND", "message": "Unknown or inactive station code."})

    src_stop = aliased(RunStop)
    dst_stop = aliased(RunStop)
    rows = db.execute(
        select(TrainRun, Train, src_stop, dst_stop)
        .join(Train, Train.train_id == TrainRun.train_id)
        .join(src_stop, and_(src_stop.run_id == TrainRun.run_id, src_stop.station_id == source.station_id))
        .join(dst_stop, and_(dst_stop.run_id == TrainRun.run_id, dst_stop.station_id == destination.station_id))
        .where(
            TrainRun.journey_date == journey_date,
            TrainRun.run_status == "SCHEDULED",
            src_stop.stop_sequence < dst_stop.stop_sequence,
            Train.is_active.is_(True),
            src_stop.departure_time > datetime.now(INDIA_TZ),
        )
        .order_by(src_stop.departure_time.asc().nulls_last(), Train.train_number)
    ).all()
    return [
        TrainSearchResult(
            run_id=run.run_id,
            train_number=train.train_number,
            train_name=train.train_name,
            journey_date=run.journey_date,
            departure_time=source_stop.departure_time,
            arrival_time=destination_stop.arrival_time,
            run_status=run.run_status,
        )
        for run, train, source_stop, destination_stop in rows
    ]


@router.get("/runs/{run_id}/availability", response_model=AvailabilityResult, tags=["Inventory"])
def availability(
    run_id: int,
    from_code: str = Query(min_length=2, max_length=10),
    to_code: str = Query(min_length=2, max_length=10),
    class_code: str | None = Query(default=None, min_length=2, max_length=10),
    db: Session = Depends(get_db),
):
    run = db.execute(select(TrainRun).where(TrainRun.run_id == run_id)).scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail={"code": "RUN_NOT_FOUND"})
    train = db.execute(select(Train).where(Train.train_id == run.train_id)).scalar_one_or_none()
    if run.run_status != "SCHEDULED" or not train or not train.is_active:
        raise HTTPException(status_code=409, detail={"code": "RUN_NOT_BOOKABLE", "message": "Availability is only shown for active, scheduled runs.", "run_status": run.run_status})

    source = db.execute(
        select(RunStop).join(Station, Station.station_id == RunStop.station_id)
        .where(RunStop.run_id == run_id, Station.station_code == from_code.strip().upper(), Station.is_active.is_(True))
    ).scalar_one_or_none()
    destination = db.execute(
        select(RunStop).join(Station, Station.station_id == RunStop.station_id)
        .where(RunStop.run_id == run_id, Station.station_code == to_code.strip().upper(), Station.is_active.is_(True))
    ).scalar_one_or_none()
    if not source or not destination or source.stop_sequence >= destination.stop_sequence:
        raise HTTPException(status_code=400, detail={"code": "INVALID_JOURNEY_SEGMENT"})
    if source.departure_time is None or source.departure_time <= datetime.now(INDIA_TZ):
        raise HTTPException(status_code=409, detail={"code": "DEPARTURE_PASSED", "message": "This train has already departed from the selected source station."})

    requested_segment = func.int4range(source.stop_sequence, destination.stop_sequence, "[)")
    conflict = (
        select(BerthOccupancy.occupancy_id)
        .where(
            BerthOccupancy.run_berth_id == RunBerth.run_berth_id,
            BerthOccupancy.segment.op("&&")(requested_segment),
        )
        .exists()
    )
    coach_query = (
        select(
            RunCoach.coach_number,
            RunCoach.class_code,
            func.count(RunBerth.run_berth_id).label("total_berths"),
            func.count(RunBerth.run_berth_id).filter(~conflict).label("available_berths"),
        )
        .outerjoin(RunBerth, RunBerth.run_coach_id == RunCoach.run_coach_id)
        .where(RunCoach.run_id == run_id)
        .group_by(RunCoach.run_coach_id, RunCoach.coach_number, RunCoach.class_code)
        .order_by(RunCoach.class_code, RunCoach.coach_number)
    )
    if class_code:
        coach_query = coach_query.where(RunCoach.class_code == class_code.strip().upper())
    rows = db.execute(coach_query).all()
    coaches = [
        {
            "coach_number": row.coach_number,
            "class_code": row.class_code,
            "total_berths": row.total_berths,
            "available_berths": row.available_berths,
        }
        for row in rows
    ]
    return AvailabilityResult(
        run_id=run_id,
        class_code=class_code.strip().upper() if class_code else None,
        source_sequence=source.stop_sequence,
        destination_sequence=destination.stop_sequence,
        total_berths=sum(row["total_berths"] for row in coaches),
        available_berths=sum(row["available_berths"] for row in coaches),
        coaches=coaches,
    )


@router.post("/runs/{run_id}/bookings", response_model=BookingResponse, status_code=status.HTTP_201_CREATED, tags=["Reservations"])
def book_train(
    run_id: int,
    payload: BookingCreate,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=100)],
    db: Session = Depends(get_db),
):
    if not IDEMPOTENCY_KEY_PATTERN.fullmatch(idempotency_key) or len(set(idempotency_key)) < 8:
        raise HTTPException(status_code=400, detail={"code": "WEAK_IDEMPOTENCY_KEY", "message": "Idempotency-Key must be a random token of 32-100 characters, such as a UUID."})
    try:
        return create_booking(db, run_id, payload, idempotency_key)
    except IdempotencyConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "IDEMPOTENCY_KEY_REUSED", "message": str(exc)}) from exc
    except ReferenceUnavailable as exc:
        raise HTTPException(status_code=409, detail={"code": "REFERENCE_UNAVAILABLE", "message": str(exc), "pnr": exc.pnr}) from exc
    except ReservationConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "NO_INVENTORY", "message": str(exc)}) from exc
    except DeparturePassed as exc:
        raise HTTPException(status_code=409, detail={"code": "DEPARTURE_PASSED", "message": str(exc)}) from exc
    except InvalidJourney as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_BOOKING", "message": str(exc)}) from exc


@router.get("/bookings/{pnr}", response_model=BookingResponse, tags=["Reservations"])
def get_booking(
    pnr: str,
    booking_reference: Annotated[str, Header(alias="X-Booking-Reference", min_length=15, max_length=40)],
    db: Session = Depends(get_db),
):
    booking = db.execute(select(Booking).where(Booking.pnr == pnr)).scalar_one_or_none()
    if not booking:
        raise HTTPException(status_code=404, detail={"code": "PNR_NOT_FOUND"})
    reference = authenticate_booking_reference(db, booking, booking_reference)
    if reference is None:
        raise HTTPException(status_code=403, detail={"code": "BOOKING_ACCESS_DENIED"})
    return booking_result(db, booking, reference)


@router.get("/passenger/bookings", response_model=list[BookingResponse], tags=["Passenger"])
def passenger_booking_history(
    booking_reference: Annotated[str, Header(alias="X-Booking-Reference", min_length=15, max_length=40)],
    db: Session = Depends(get_db),
):
    bookings = bookings_for_reference(db, booking_reference)
    return [booking_result(db, item, reference) for item, reference in bookings]


@router.delete("/bookings/{pnr}/passengers/{passenger_id}", response_model=CancellationResponse, tags=["Cancellations"])
def cancel_booking_passenger(
    pnr: str,
    passenger_id: int,
    booking_reference: Annotated[str, Header(alias="X-Booking-Reference", min_length=15, max_length=40)],
    db: Session = Depends(get_db),
):
    try:
        return cancel_passenger(db, pnr, passenger_id, booking_reference)
    except CancellationNotAllowed as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "CANCELLATION_NOT_ALLOWED", "message": str(exc)},
        ) from exc
    except InvalidJourney as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "CANCELLATION_NOT_FOUND", "message": str(exc)},
        ) from exc
