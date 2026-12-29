from datetime import date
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
    IdempotencyConflict, InvalidJourney, ReservationConflict,
    booking_result, cancel_passenger, create_booking,
)

router = APIRouter()


@router.get("/trains/search", response_model=list[TrainSearchResult], tags=["Trains"])
def search_trains(
    from_code: str = Query(min_length=2, max_length=10),
    to_code: str = Query(min_length=2, max_length=10),
    journey_date: date = Query(...),
    db: Session = Depends(get_db),
):
    source = db.execute(select(Station).where(Station.station_code == from_code.strip().upper())).scalar_one_or_none()
    destination = db.execute(select(Station).where(Station.station_code == to_code.strip().upper())).scalar_one_or_none()
    if not source or not destination:
        raise HTTPException(status_code=404, detail={"code": "STATION_NOT_FOUND", "message": "Unknown station code."})

    src_stop = aliased(RunStop)
    dst_stop = aliased(RunStop)
    rows = db.execute(
        select(TrainRun, Train)
        .join(Train, Train.train_id == TrainRun.train_id)
        .join(src_stop, and_(src_stop.run_id == TrainRun.run_id, src_stop.station_id == source.station_id))
        .join(dst_stop, and_(dst_stop.run_id == TrainRun.run_id, dst_stop.station_id == destination.station_id))
        .where(
            TrainRun.journey_date == journey_date,
            TrainRun.run_status == "SCHEDULED",
            src_stop.stop_sequence < dst_stop.stop_sequence,
            Train.is_active.is_(True),
        )
        .order_by(Train.train_number)
    ).all()
    return [
        TrainSearchResult(
            run_id=run.run_id,
            train_number=train.train_number,
            train_name=train.train_name,
            journey_date=run.journey_date,
        )
        for run, train in rows
    ]


@router.get("/runs/{run_id}/availability", response_model=AvailabilityResult, tags=["Inventory"])
def availability(
    run_id: int,
    from_code: str = Query(min_length=2, max_length=10),
    to_code: str = Query(min_length=2, max_length=10),
    class_code: str = Query(default="SL", min_length=2, max_length=10),
    db: Session = Depends(get_db),
):
    source = db.execute(
        select(RunStop).join(Station, Station.station_id == RunStop.station_id)
        .where(RunStop.run_id == run_id, Station.station_code == from_code.strip().upper())
    ).scalar_one_or_none()
    destination = db.execute(
        select(RunStop).join(Station, Station.station_id == RunStop.station_id)
        .where(RunStop.run_id == run_id, Station.station_code == to_code.strip().upper())
    ).scalar_one_or_none()
    if not source or not destination or source.stop_sequence >= destination.stop_sequence:
        raise HTTPException(status_code=400, detail={"code": "INVALID_JOURNEY_SEGMENT"})

    berth_filter = and_(
        RunCoach.run_id == run_id,
        RunCoach.class_code == class_code.strip().upper(),
    )
    total = db.execute(
        select(func.count(RunBerth.run_berth_id))
        .join(RunCoach, RunCoach.run_coach_id == RunBerth.run_coach_id)
        .where(berth_filter)
    ).scalar_one()
    requested_segment = func.int4range(source.stop_sequence, destination.stop_sequence, "[)")
    conflict = (
        select(BerthOccupancy.occupancy_id)
        .where(
            BerthOccupancy.run_berth_id == RunBerth.run_berth_id,
            BerthOccupancy.segment.op("&&")(requested_segment),
        )
        .exists()
    )
    available = db.execute(
        select(func.count(RunBerth.run_berth_id))
        .join(RunCoach, RunCoach.run_coach_id == RunBerth.run_coach_id)
        .where(berth_filter, ~conflict)
    ).scalar_one()
    return AvailabilityResult(
        run_id=run_id,
        class_code=class_code.strip().upper(),
        source_sequence=source.stop_sequence,
        destination_sequence=destination.stop_sequence,
        total_berths=total,
        available_berths=available,
    )


@router.post("/runs/{run_id}/bookings", response_model=BookingResponse, status_code=status.HTTP_201_CREATED, tags=["Reservations"])
def book_train(
    run_id: int,
    payload: BookingCreate,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=100)],
    db: Session = Depends(get_db),
):
    try:
        return create_booking(db, run_id, payload, idempotency_key)
    except IdempotencyConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "IDEMPOTENCY_KEY_REUSED", "message": str(exc)}) from exc
    except ReservationConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "NO_INVENTORY", "message": str(exc)}) from exc
    except InvalidJourney as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_BOOKING", "message": str(exc)}) from exc


@router.get("/bookings/{pnr}", response_model=BookingResponse, tags=["Reservations"])
def get_booking(pnr: str, db: Session = Depends(get_db)):
    booking = db.execute(select(Booking).where(Booking.pnr == pnr)).scalar_one_or_none()
    if not booking:
        raise HTTPException(status_code=404, detail={"code": "PNR_NOT_FOUND"})
    return booking_result(db, booking)


@router.delete("/bookings/{pnr}/passengers/{passenger_id}", response_model=CancellationResponse, tags=["Cancellations"])
def cancel_booking_passenger(pnr: str, passenger_id: int, db: Session = Depends(get_db)):
    try:
        return cancel_passenger(db, pnr, passenger_id)
    except InvalidJourney as exc:
        raise HTTPException(status_code=404, detail={"code": "CANCELLATION_NOT_ALLOWED", "message": str(exc)}) from exc
