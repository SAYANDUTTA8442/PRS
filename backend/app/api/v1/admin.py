from datetime import datetime, timezone
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.models.entities import AdminUser, AuditLog, Booking, Station, Train, TrainRun
from app.schemas import AdminLogin, AdminToken, AdminUserResult, StationCreate, StationResult, TrainCreate, TrainResult
from app.security import create_access_token, decode_access_token, verify_password

router = APIRouter(prefix="/admin", tags=["Administration"])
bearer = HTTPBearer(auto_error=False)


def current_admin(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Session = Depends(get_db),
) -> AdminUser:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Authentication required", headers={"WWW-Authenticate": "Bearer"})
    try:
        claims = decode_access_token(credentials.credentials)
        user_id = int(claims["sub"])
    except (jwt.PyJWTError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired access token", headers={"WWW-Authenticate": "Bearer"}) from exc
    user = db.get(AdminUser, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="Account is inactive or unavailable")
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
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid username or password")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account is inactive")
    try:
        token = create_access_token(str(user.user_id), user.role)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="Authentication is not configured") from exc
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
    except Exception:
        db.rollback()
        raise HTTPException(status_code=409, detail="Station code already exists or data is invalid")
    return station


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
    except Exception:
        db.rollback()
        raise HTTPException(status_code=409, detail="Train number already exists or data is invalid")
    return train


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
