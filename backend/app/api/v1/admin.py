from datetime import date, datetime, time as dt_time, timedelta, timezone
from typing import Annotated
from zoneinfo import ZoneInfo

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.models.entities import (
    AdminUser, AuditLog, BookingEvent, BerthOccupancy, Booking, BookingPassenger, Reservation,
    RunBerth, RunCoach, RunStop, Station, Train, TrainRun, TrainStop,
)
from app.schemas import CLASS_BERTH_TYPES
from app.schemas import (
    AdminLogin, AdminToken, AdminTrainRunResult, AdminUserResult,
    RouteStopInput, RouteStopsReplace, RunStatusResult, StationCreate, StationResult, StationUpdate, TrainRunCreate,
    TrainCreate, TrainResult, TrainUpdate, RunStatusUpdate, RunCoachCreate, BerthLayoutReplace,
)
from app.security import (
    AuthNotConfigured, create_access_token, decode_access_token, reject_unknown_user, verify_password,
)
from app.observability import request_id_context

router = APIRouter(prefix="/admin", tags=["Administration"])
bearer = HTTPBearer(auto_error=False)
INDIA_TZ = ZoneInfo("Asia/Kolkata")
ADMIN_ROLES = ("ADMIN", "OPERATIONS", "VIEWER")


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def _not_configured() -> HTTPException:
    return HTTPException(status_code=503, detail={
        "code": "AUTH_NOT_CONFIGURED", "message": "Authentication is not configured on the server."})


def current_admin(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Session = Depends(get_db),
) -> AdminUser:
    if credentials is None:
        raise _unauthorized("Authentication required")
    try:
        claims = decode_access_token(credentials.credentials)
        user_id = int(claims["sub"])
    except AuthNotConfigured as exc:
        raise _not_configured() from exc
    except (jwt.PyJWTError, ValueError, KeyError, TypeError) as exc:
        raise _unauthorized("Invalid or expired access token") from exc
    # A correctly signed token for a non-staff role must never resolve to the
    # staff account that happens to share its numeric subject.
    if claims.get("role") not in ADMIN_ROLES:
        raise HTTPException(status_code=403, detail="Administrator access required")
    user = db.get(AdminUser, user_id)
    if user is None or not user.is_active:
        raise _unauthorized("Account is inactive or unavailable")
    return user


def require_roles(*roles: str):
    def dependency(user: AdminUser = Depends(current_admin)) -> AdminUser:
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return user
    return dependency


def record_audit(db: Session, actor: AdminUser, action: str, entity_type: str, entity_id: str, details: dict):
    db.add(AuditLog(
        actor_user_id=actor.user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details,
    ))


@router.post("/login", response_model=AdminToken)
def login(payload: AdminLogin, db: Session = Depends(get_db)):
    user = db.execute(select(AdminUser).where(AdminUser.username == payload.username.strip().lower())).scalar_one_or_none()
    if user is None:
        reject_unknown_user(payload.password)
        raise _unauthorized("Invalid username or password")
    if not verify_password(payload.password, user.password_hash):
        raise _unauthorized("Invalid username or password")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account is inactive")
    try:
        token = create_access_token(str(user.user_id), user.role)
    except AuthNotConfigured as exc:
        raise _not_configured() from exc
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    return AdminToken(access_token=token, expires_in=settings.access_token_expire_minutes * 60, user=AdminUserResult.model_validate(user))


@router.get("/me", response_model=AdminUserResult)
def me(user: AdminUser = Depends(current_admin)):
    return user


@router.get("/overview")
def overview(
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN", "OPERATIONS", "VIEWER")),
):
    return {
        "stations": db.execute(select(func.count(Station.station_id))).scalar_one(),
        "active_stations": db.execute(select(func.count(Station.station_id)).where(Station.is_active.is_(True))).scalar_one(),
        "trains": db.execute(select(func.count(Train.train_id))).scalar_one(),
        "active_trains": db.execute(select(func.count(Train.train_id)).where(Train.is_active.is_(True))).scalar_one(),
        "scheduled_runs": db.execute(select(func.count(TrainRun.run_id)).where(TrainRun.run_status == "SCHEDULED")).scalar_one(),
        "bookings": db.execute(select(func.count(Booking.booking_id))).scalar_one(),
    }


@router.get("/stations", response_model=list[StationResult])
def list_stations(
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN", "OPERATIONS", "VIEWER")),
):
    return db.execute(select(Station).order_by(Station.station_code)).scalars().all()


@router.post("/stations", response_model=StationResult, status_code=status.HTTP_201_CREATED)
def create_station(
    payload: StationCreate,
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN", "OPERATIONS")),
):
    station = Station(
        station_code=payload.station_code.strip().upper(),
        station_name=payload.station_name.strip(),
        city=payload.city.strip() if payload.city else None,
        state=payload.state.strip() if payload.state else None,
    )
    db.add(station)
    try:
        db.flush()
        record_audit(db, user, "CREATE", "STATION", str(station.station_id), {"station_code": station.station_code})
        db.commit()
        db.refresh(station)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Station code already exists or data is invalid") from exc
    return station


@router.put("/stations/{station_id}", response_model=StationResult)
def update_station(
    station_id: int,
    payload: StationUpdate,
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN", "OPERATIONS")),
):
    station = db.execute(select(Station).where(Station.station_id == station_id).with_for_update()).scalar_one_or_none()
    if station is None:
        raise HTTPException(status_code=404, detail="Station not found")
    before = {"station_code": station.station_code, "station_name": station.station_name, "is_active": station.is_active}
    station.station_code = payload.station_code.strip().upper()
    station.station_name = payload.station_name.strip()
    station.city = (payload.city or "").strip() or None
    station.state = (payload.state or "").strip() or None
    station.is_active = payload.is_active
    try:
        db.flush()
        record_audit(db, user, "UPDATE", "STATION", str(station_id), {
            "before": before,
            "after": {"station_code": station.station_code, "station_name": station.station_name, "is_active": station.is_active},
        })
        db.commit()
        db.refresh(station)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Station code already exists or data is invalid") from exc
    return station


@router.delete("/stations/{station_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_station(
    station_id: int,
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN")),
):
    station = db.execute(select(Station).where(Station.station_id == station_id).with_for_update()).scalar_one_or_none()
    if station is None:
        raise HTTPException(status_code=404, detail="Station not found")
    in_use = "This station is used by a route, train run or booking. Deactivate it instead."
    references = (
        select(TrainStop.station_id).where(TrainStop.station_id == station_id),
        select(RunStop.station_id).where(RunStop.station_id == station_id),
        select(Booking.booking_id).where(
            (Booking.source_station_id == station_id) | (Booking.destination_station_id == station_id)),
    )
    if any(db.execute(query.limit(1)).first() for query in references):
        raise HTTPException(status_code=409, detail=in_use)
    record_audit(db, user, "DELETE", "STATION", str(station_id), {"station_code": station.station_code})
    db.delete(station)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=in_use) from exc
    return None


@router.get("/trains", response_model=list[TrainResult])
def list_trains(
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN", "OPERATIONS", "VIEWER")),
):
    return db.execute(select(Train).order_by(Train.train_number)).scalars().all()


@router.post("/trains", response_model=TrainResult, status_code=status.HTTP_201_CREATED)
def create_train(
    payload: TrainCreate,
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN", "OPERATIONS")),
):
    train = Train(
        train_number=payload.train_number.strip(),
        train_name=payload.train_name.strip(),
        train_type=payload.train_type.strip() if payload.train_type else None,
    )
    db.add(train)
    try:
        db.flush()
        record_audit(db, user, "CREATE", "TRAIN", str(train.train_id), {"train_number": train.train_number})
        db.commit()
        db.refresh(train)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Train number already exists or data is invalid") from exc
    return train


@router.put("/trains/{train_id}", response_model=TrainResult)
def update_train(
    train_id: int,
    payload: TrainUpdate,
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN", "OPERATIONS")),
):
    train = db.execute(select(Train).where(Train.train_id == train_id).with_for_update()).scalar_one_or_none()
    if train is None:
        raise HTTPException(status_code=404, detail="Train not found")
    before = {"train_number": train.train_number, "train_name": train.train_name, "is_active": train.is_active}
    train.train_number = payload.train_number.strip().upper()
    train.train_name = payload.train_name.strip()
    train.train_type = (payload.train_type or "").strip() or None
    train.is_active = payload.is_active
    try:
        db.flush()
        record_audit(db, user, "UPDATE", "TRAIN", str(train_id), {
            "before": before,
            "after": {"train_number": train.train_number, "train_name": train.train_name, "is_active": train.is_active},
        })
        db.commit()
        db.refresh(train)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Train number already exists or data is invalid") from exc
    return train


@router.delete("/trains/{train_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_train(
    train_id: int,
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN")),
):
    # Same row lock as run creation, so a run cannot appear mid-delete.
    train = db.execute(select(Train).where(Train.train_id == train_id).with_for_update()).scalar_one_or_none()
    if train is None:
        raise HTTPException(status_code=404, detail="Train not found")
    if db.execute(select(TrainRun.run_id).where(TrainRun.train_id == train_id).limit(1)).first():
        raise HTTPException(status_code=409, detail="This train has scheduled or past runs. Deactivate it instead.")
    db.execute(delete(TrainStop).where(TrainStop.train_id == train_id))
    record_audit(db, user, "DELETE", "TRAIN", str(train_id), {"train_number": train.train_number})
    db.delete(train)
    db.commit()
    return None


def _route_stops_response(db: Session, train_id: int):
    rows = db.execute(
        select(TrainStop, Station)
        .join(Station, Station.station_id == TrainStop.station_id)
        .where(TrainStop.train_id == train_id)
        .order_by(TrainStop.stop_sequence)
    ).all()
    return [
        {
            "stop_sequence": stop.stop_sequence,
            "station_id": station.station_id,
            "station_code": station.station_code,
            "station_name": station.station_name,
            "arrival_time": stop.arrival_time,
            "departure_time": stop.departure_time,
            "day_offset": stop.day_offset,
        }
        for stop, station in rows
    ]


def _validate_route_stops(db: Session, stops: list[RouteStopInput]):
    if len(stops) < 2:
        raise HTTPException(status_code=422, detail="A route must contain at least two stops")
    if [item.stop_sequence for item in stops] != list(range(1, len(stops) + 1)):
        raise HTTPException(status_code=422, detail="Stop sequence must be consecutive and start at 1")
    station_ids = [item.station_id for item in stops]
    if len(set(station_ids)) != len(station_ids):
        raise HTTPException(status_code=422, detail="A station may appear only once in a train route")
    active_ids = set(db.execute(
        select(Station.station_id).where(
            Station.station_id.in_(station_ids),
            Station.is_active.is_(True),
        )
    ).scalars().all())
    if active_ids != set(station_ids):
        raise HTTPException(status_code=422, detail="Every route stop must reference an active station")
    if stops[0].departure_time is None:
        raise HTTPException(status_code=422, detail="The origin stop requires a departure time")
    if stops[-1].arrival_time is None:
        raise HTTPException(status_code=422, detail="The terminal stop requires an arrival time")

    previous_event = None
    for stop in stops:
        if stop.arrival_time is None and stop.departure_time is None:
            raise HTTPException(status_code=422, detail="Each stop requires an arrival or departure time")
        day = stop.day_offset
        arrival = (
            datetime.combine(date(2000, 1, 1) + timedelta(days=day), stop.arrival_time).replace(tzinfo=INDIA_TZ)
            if stop.arrival_time is not None else None
        )
        departure = (
            datetime.combine(date(2000, 1, 1) + timedelta(days=day), stop.departure_time).replace(tzinfo=INDIA_TZ)
            if stop.departure_time is not None else None
        )
        if arrival is not None and departure is not None and departure < arrival:
            raise HTTPException(status_code=422, detail=f"Departure precedes arrival at stop {stop.stop_sequence}")
        first_event = arrival or departure
        last_event = departure or arrival
        if previous_event is not None and first_event < previous_event:
            raise HTTPException(status_code=422, detail=f"Timetable moves backwards at stop {stop.stop_sequence}")
        previous_event = last_event


def _run_datetime(journey_date: date, day_offset: int, value: dt_time | None):
    if value is None:
        return None
    local_date = journey_date + timedelta(days=day_offset)
    return datetime.combine(local_date, value).replace(tzinfo=INDIA_TZ)


def _run_response(db: Session, run: TrainRun, train: Train):
    rows = db.execute(
        select(RunStop, Station)
        .join(Station, Station.station_id == RunStop.station_id)
        .where(RunStop.run_id == run.run_id)
        .order_by(RunStop.stop_sequence)
    ).all()
    return {
        "run_id": run.run_id,
        "train_id": train.train_id,
        "train_number": train.train_number,
        "train_name": train.train_name,
        "journey_date": run.journey_date,
        "run_status": run.run_status,
        "stops": [
            {
                "stop_sequence": stop.stop_sequence,
                "station_id": station.station_id,
                "station_code": station.station_code,
                "station_name": station.station_name,
                "arrival_time": stop.arrival_time.astimezone(INDIA_TZ) if stop.arrival_time is not None else None,
                "departure_time": stop.departure_time.astimezone(INDIA_TZ) if stop.departure_time is not None else None,
            }
            for stop, station in rows
        ],
    }


@router.get("/trains/{train_id}/stops")
def get_train_route(
    train_id: int,
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN", "OPERATIONS", "VIEWER")),
):
    if db.get(Train, train_id) is None:
        raise HTTPException(status_code=404, detail="Train not found")
    return _route_stops_response(db, train_id)


@router.put("/trains/{train_id}/stops")
def replace_train_route(
    train_id: int,
    payload: RouteStopsReplace,
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN", "OPERATIONS")),
):
    # Lock the train row so route edits cannot race with run creation.
    train = db.execute(select(Train).where(Train.train_id == train_id).with_for_update()).scalar_one_or_none()
    if train is None:
        raise HTTPException(status_code=404, detail="Train not found")
    if not train.is_active:
        raise HTTPException(status_code=409, detail="Inactive trains cannot have their routes changed")
    if db.execute(select(TrainRun.run_id).where(TrainRun.train_id == train_id).limit(1)).first():
        raise HTTPException(status_code=409, detail="Route templates are immutable after the first dated run is created")
    _validate_route_stops(db, payload.stops)

    db.execute(TrainStop.__table__.delete().where(TrainStop.train_id == train_id))
    db.add_all([
        TrainStop(
            train_id=train_id,
            station_id=item.station_id,
            stop_sequence=item.stop_sequence,
            arrival_time=item.arrival_time,
            departure_time=item.departure_time,
            day_offset=item.day_offset,
        )
        for item in payload.stops
    ])
    try:
        record_audit(
            db, user, "REPLACE_ROUTE", "TRAIN", str(train_id),
            {"stop_count": len(payload.stops), "station_ids": [item.station_id for item in payload.stops]},
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Route could not be saved") from exc
    return _route_stops_response(db, train_id)


@router.get("/runs", response_model=list[AdminTrainRunResult])
def list_train_runs(
    journey_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN", "OPERATIONS", "VIEWER")),
):
    stmt = select(TrainRun, Train).join(Train, Train.train_id == TrainRun.train_id)
    if journey_date is not None:
        stmt = stmt.where(TrainRun.journey_date == journey_date)
    rows = db.execute(stmt.order_by(TrainRun.journey_date.desc(), Train.train_number).limit(100)).all()
    return [_run_response(db, run, train) for run, train in rows]


@router.get("/runs/{run_id}", response_model=AdminTrainRunResult)
def get_train_run(
    run_id: int,
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN", "OPERATIONS", "VIEWER")),
):
    row = db.execute(
        select(TrainRun, Train)
        .join(Train, Train.train_id == TrainRun.train_id)
        .where(TrainRun.run_id == run_id)
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Train run not found")
    return _run_response(db, row[0], row[1])


@router.post("/runs", response_model=AdminTrainRunResult, status_code=status.HTTP_201_CREATED)
def create_train_run(
    payload: TrainRunCreate,
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN", "OPERATIONS")),
):
    if payload.journey_date < datetime.now(INDIA_TZ).date():
        raise HTTPException(status_code=422, detail="Journey date cannot be in the past")
    # The same lock used by route replacement makes the template snapshot atomic.
    train = db.execute(
        select(Train).where(Train.train_id == payload.train_id).with_for_update()
    ).scalar_one_or_none()
    if train is None:
        raise HTTPException(status_code=404, detail="Train not found")
    if not train.is_active:
        raise HTTPException(status_code=409, detail="Inactive trains cannot be scheduled")
    if db.execute(
        select(TrainRun.run_id).where(
            TrainRun.train_id == payload.train_id,
            TrainRun.journey_date == payload.journey_date,
        )
    ).first():
        raise HTTPException(status_code=409, detail="A run for this train and date already exists")

    template = db.execute(
        select(TrainStop).where(TrainStop.train_id == payload.train_id).order_by(TrainStop.stop_sequence)
    ).scalars().all()
    if len(template) < 2:
        raise HTTPException(status_code=409, detail="Configure a route with at least two stops before scheduling")
    run = TrainRun(train_id=train.train_id, journey_date=payload.journey_date, run_status="SCHEDULED")
    db.add(run)
    try:
        db.flush()
        db.add_all([
            RunStop(
                run_id=run.run_id,
                station_id=stop.station_id,
                stop_sequence=stop.stop_sequence,
                arrival_time=_run_datetime(payload.journey_date, stop.day_offset, stop.arrival_time),
                departure_time=_run_datetime(payload.journey_date, stop.day_offset, stop.departure_time),
            )
            for stop in template
        ])
        record_audit(
            db, user, "SCHEDULE_RUN", "TRAIN_RUN", str(run.run_id),
            {"train_id": train.train_id, "journey_date": payload.journey_date.isoformat(), "stop_count": len(template)},
        )
        db.commit()
        db.refresh(run)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A run for this train and date already exists or the schedule is invalid") from exc
    except Exception:
        db.rollback()
        raise
    return _run_response(db, run, train)




RUN_TRANSITIONS = {
    "SCHEDULED": {"BOARDING", "CANCELLED"},
    "BOARDING": {"DEPARTED", "CANCELLED"},
    "DEPARTED": {"ARRIVED"},
    "ARRIVED": set(),
    "CANCELLED": set(),
}
def _locked_run(db: Session, run_id: int) -> TrainRun:
    run = db.execute(
        select(TrainRun).where(TrainRun.run_id == run_id).with_for_update()
    ).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=404, detail="Train run not found")
    return run


def _ensure_inventory_editable(db: Session, run: TrainRun):
    if run.run_status != "SCHEDULED":
        raise HTTPException(status_code=409, detail="Inventory can only be edited while the run is SCHEDULED")
    has_booking = db.execute(
        select(Booking.booking_id).where(Booking.run_id == run.run_id).limit(1)
    ).first()
    if has_booking:
        raise HTTPException(status_code=409, detail="Inventory is locked because bookings already exist for this run")


def _coach_response(db: Session, coach: RunCoach):
    berths = db.execute(
        select(RunBerth).where(RunBerth.run_coach_id == coach.run_coach_id).order_by(RunBerth.berth_number)
    ).scalars().all()
    return {
        "run_coach_id": coach.run_coach_id,
        "run_id": coach.run_id,
        "coach_number": coach.coach_number,
        "class_code": coach.class_code,
        "berth_count": len(berths),
        "berths": [
            {"run_berth_id": berth.run_berth_id, "berth_number": berth.berth_number, "berth_type": berth.berth_type}
            for berth in berths
        ],
    }


@router.get("/runs/{run_id}/cancellation-impact")
def cancellation_impact(
    run_id: int,
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN", "OPERATIONS")),
):
    if db.get(TrainRun, run_id) is None:
        raise HTTPException(status_code=404, detail="Train run not found")
    bookings, passengers = db.execute(
        select(func.count(func.distinct(Booking.booking_id)), func.count(BookingPassenger.passenger_id))
        .join(BookingPassenger, BookingPassenger.booking_id == Booking.booking_id)
        .where(Booking.run_id == run_id, Booking.booking_status != "CANCELLED",
               BookingPassenger.passenger_status != "CANCELLED")
    ).one()
    return {"bookings": bookings, "passengers": passengers}


CANCELLATION_COUNTS = ("bookings_cancelled", "passengers_affected", "occupancy_released")


def _cancellation_replay(db: Session, run_id: int) -> dict:
    """Report the original cancellation from its audit row; nothing is written."""
    original = db.execute(
        select(AuditLog)
        .where(AuditLog.action == "TRANSITION_RUN", AuditLog.entity_type == "TRAIN_RUN",
               AuditLog.entity_id == str(run_id), AuditLog.details["to"].astext == "CANCELLED")
        .order_by(AuditLog.audit_id)
        .limit(1)
    ).scalar_one_or_none()
    details = original.details if original else {}
    return {
        "run_id": run_id, "run_status": "CANCELLED",
        "cancelled_now": False, "already_cancelled": True,
        # Missing means unrecorded (cancelled before v0.9.6.2), never zero.
        **{key: details.get(key) for key in CANCELLATION_COUNTS},
        "cancelled_at": details.get("cancelled_at") or (original.created_at if original else None),
    }


@router.patch("/runs/{run_id}/status", response_model=RunStatusResult, response_model_exclude_unset=True)
def transition_run_status(
    run_id: int,
    payload: RunStatusUpdate,
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN", "OPERATIONS")),
):
    run = _locked_run(db, run_id)
    current = run.run_status
    target = payload.run_status
    if current == target == "CANCELLED":
        return _cancellation_replay(db, run.run_id)
    if target not in RUN_TRANSITIONS.get(current, set()):
        raise HTTPException(status_code=409, detail=f"Invalid run transition: {current} -> {target}")

    summary = {}
    if target == "CANCELLED":
        summary = {"bookings_cancelled": 0, "passengers_affected": 0, "occupancy_released": 0,
                   "cancelled_at": datetime.now(timezone.utc)}
        booking_ids = db.execute(
            select(Booking.booking_id).where(Booking.run_id == run_id, Booking.booking_status != "CANCELLED")
        ).scalars().all()
        passenger_ids = db.execute(
            select(BookingPassenger.passenger_id)
            .join(Booking, Booking.booking_id == BookingPassenger.booking_id)
            .where(Booking.run_id == run_id)
        ).scalars().all()
        summary["bookings_cancelled"] = len(booking_ids)
        if booking_ids:
            summary["passengers_affected"] = db.scalar(
                select(func.count()).select_from(BookingPassenger).where(
                    BookingPassenger.booking_id.in_(booking_ids),
                    BookingPassenger.passenger_status != "CANCELLED"))
        reservation_ids = db.execute(
            select(Reservation.reservation_id).where(Reservation.passenger_id.in_(passenger_ids))
        ).scalars().all() if passenger_ids else []
        if reservation_ids:
            summary["occupancy_released"] = db.execute(
                delete(BerthOccupancy).where(BerthOccupancy.reservation_id.in_(reservation_ids))).rowcount
            db.execute(
                update(Reservation).where(Reservation.reservation_id.in_(reservation_ids))
                .values(reservation_status="CANCELLED")
            )
        if passenger_ids:
            db.execute(
                update(BookingPassenger).where(BookingPassenger.passenger_id.in_(passenger_ids))
                .values(passenger_status="CANCELLED")
            )
        if booking_ids:
            db.execute(
                update(Booking).where(Booking.booking_id.in_(booking_ids))
                .values(booking_status="CANCELLED")
            )
            request_id = request_id_context.get()
            db.add_all([
                BookingEvent(
                    booking_id=booking_id,
                    event_type="BOOKING_CANCELLED",
                    actor_type="ADMIN",
                    request_id=request_id if request_id != "-" else None,
                    details={"reason": "train_run_cancelled", "run_id": run_id},
                )
                for booking_id in booking_ids
            ])

    run.run_status = target
    # The audit row commits with the cancellation, so it is the durable record a
    # retry reads back. The timestamp is stored as text to replay it exactly.
    recorded = {**summary, "cancelled_at": summary["cancelled_at"].isoformat()} if summary else {}
    record_audit(db, user, "TRANSITION_RUN", "TRAIN_RUN", str(run_id),
                 {"from": current, "to": target, **recorded})
    db.commit()
    db.refresh(run)
    if target == "CANCELLED":
        summary.update(cancelled_now=True, already_cancelled=False)
    return {"run_id": run.run_id, "run_status": run.run_status, **summary}


@router.get("/runs/{run_id}/coaches")
def list_run_coaches(
    run_id: int,
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN", "OPERATIONS", "VIEWER")),
):
    if db.get(TrainRun, run_id) is None:
        raise HTTPException(status_code=404, detail="Train run not found")
    coaches = db.execute(
        select(RunCoach).where(RunCoach.run_id == run_id).order_by(RunCoach.coach_number)
    ).scalars().all()
    return [_coach_response(db, coach) for coach in coaches]


@router.post("/runs/{run_id}/coaches", status_code=status.HTTP_201_CREATED)
def create_run_coach(
    run_id: int,
    payload: RunCoachCreate,
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN", "OPERATIONS")),
):
    run = _locked_run(db, run_id)
    _ensure_inventory_editable(db, run)
    coach = RunCoach(
        run_id=run_id,
        coach_number=payload.coach_number.strip().upper(),
        class_code=payload.class_code.strip().upper(),
    )
    db.add(coach)
    try:
        db.flush()
        record_audit(db, user, "CREATE_COACH", "RUN_COACH", str(coach.run_coach_id),
                     {"run_id": run_id, "coach_number": coach.coach_number, "class_code": coach.class_code})
        db.commit()
        db.refresh(coach)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Coach number already exists for this run") from exc
    return _coach_response(db, coach)


@router.delete("/coaches/{coach_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_run_coach(
    coach_id: int,
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN", "OPERATIONS")),
):
    coach = db.execute(
        select(RunCoach).where(RunCoach.run_coach_id == coach_id).with_for_update()
    ).scalar_one_or_none()
    if coach is None:
        raise HTTPException(status_code=404, detail="Coach not found")
    run = _locked_run(db, coach.run_id)
    _ensure_inventory_editable(db, run)
    db.execute(delete(RunBerth).where(RunBerth.run_coach_id == coach_id))
    record_audit(db, user, "DELETE_COACH", "RUN_COACH", str(coach_id),
                 {"run_id": run.run_id, "coach_number": coach.coach_number})
    db.delete(coach)
    db.commit()
    return None


@router.put("/coaches/{coach_id}/berths")
def replace_coach_berths(
    coach_id: int,
    payload: BerthLayoutReplace,
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN", "OPERATIONS")),
):
    coach = db.execute(
        select(RunCoach).where(RunCoach.run_coach_id == coach_id).with_for_update()
    ).scalar_one_or_none()
    if coach is None:
        raise HTTPException(status_code=404, detail="Coach not found")
    run = _locked_run(db, coach.run_id)
    _ensure_inventory_editable(db, run)
    allowed_for_class = CLASS_BERTH_TYPES.get(coach.class_code)
    if allowed_for_class is None:
        raise HTTPException(status_code=422, detail=f"Unsupported coach class: {coach.class_code}")
    else:
        invalid_for_class = sorted(set(payload.berth_types) - allowed_for_class)
        if invalid_for_class:
            raise HTTPException(
                status_code=422,
                detail=f"Berth types {', '.join(invalid_for_class)} are incompatible with class {coach.class_code}",
            )
    db.execute(delete(RunBerth).where(RunBerth.run_coach_id == coach_id))
    db.add_all([
        RunBerth(run_coach_id=coach_id, berth_number=number, berth_type=berth_type)
        for number, berth_type in enumerate(payload.berth_types, start=1)
    ])
    record_audit(db, user, "REPLACE_BERTH_LAYOUT", "RUN_COACH", str(coach_id),
                 {"run_id": run.run_id, "coach_number": coach.coach_number,
                  "berth_count": len(payload.berth_types)})
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Berth layout could not be saved") from exc
    db.refresh(coach)
    return _coach_response(db, coach)


@router.get("/audit")
def list_audit_logs(
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN")),
):
    rows = db.execute(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(100)).scalars().all()
    return [
        {
            "audit_id": row.audit_id,
            "actor_user_id": row.actor_user_id,
            "action": row.action,
            "entity_type": row.entity_type,
            "entity_id": row.entity_id,
            "details": row.details,
            "created_at": row.created_at,
        }
        for row in rows
    ]



@router.get("/booking-events")
def list_booking_events(
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_roles("ADMIN")),
):
    """Read passenger booking lifecycle events without exposing names or credentials."""
    rows = db.execute(
        select(BookingEvent)
        .order_by(BookingEvent.created_at.desc(), BookingEvent.event_id.desc())
        .limit(200)
    ).scalars().all()
    return [
        {
            "event_id": row.event_id,
            "booking_id": row.booking_id,
            "event_type": row.event_type,
            "actor_type": row.actor_type,
            "request_id": row.request_id,
            "details": row.details,
            "created_at": row.created_at,
        }
        for row in rows
    ]
