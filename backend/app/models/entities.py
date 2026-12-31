from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey,
    Identity, Index, Integer, Numeric, String, Time, UniqueConstraint, func
)
from sqlalchemy.dialects.postgresql import INT4RANGE, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class Station(Base):
    __tablename__ = "stations"
    station_id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    station_code: Mapped[str] = mapped_column(String(10), unique=True, nullable=False)
    station_name: Mapped[str] = mapped_column(String(150), nullable=False)
    city: Mapped[str | None] = mapped_column(String(100))
    state: Mapped[str | None] = mapped_column(String(100))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Train(Base):
    __tablename__ = "trains"
    train_id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    train_number: Mapped[str] = mapped_column(String(10), unique=True, nullable=False)
    train_name: Mapped[str] = mapped_column(String(150), nullable=False)
    train_type: Mapped[str | None] = mapped_column(String(50))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class TrainStop(Base):
    __tablename__ = "train_stops"
    __table_args__ = (
        UniqueConstraint("train_id", "stop_sequence"),
        UniqueConstraint("train_id", "station_id"),
        CheckConstraint("stop_sequence >= 1", name="ck_train_stops_sequence_positive"),
        CheckConstraint("day_offset >= 0 AND day_offset <= 7", name="ck_train_stops_day_offset_range"),
    )
    stop_id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    train_id: Mapped[int] = mapped_column(ForeignKey("trains.train_id"), nullable=False)
    station_id: Mapped[int] = mapped_column(ForeignKey("stations.station_id"), nullable=False)
    stop_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    arrival_time: Mapped[object | None] = mapped_column(Time)
    departure_time: Mapped[object | None] = mapped_column(Time)
    day_offset: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class TrainRun(Base):
    __tablename__ = "train_runs"
    __table_args__ = (UniqueConstraint("train_id", "journey_date"),)
    run_id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    train_id: Mapped[int] = mapped_column(ForeignKey("trains.train_id"), nullable=False)
    journey_date: Mapped[object] = mapped_column(Date, nullable=False)
    run_status: Mapped[str] = mapped_column(String(20), default="SCHEDULED", nullable=False)


class RunStop(Base):
    __tablename__ = "run_stops"
    __table_args__ = (UniqueConstraint("run_id", "stop_sequence"),)
    run_stop_id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("train_runs.run_id"), nullable=False)
    station_id: Mapped[int] = mapped_column(ForeignKey("stations.station_id"), nullable=False)
    stop_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    arrival_time: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    departure_time: Mapped[object | None] = mapped_column(DateTime(timezone=True))


class RunCoach(Base):
    __tablename__ = "run_coaches"
    __table_args__ = (UniqueConstraint("run_id", "coach_number"),)
    run_coach_id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("train_runs.run_id"), nullable=False)
    coach_number: Mapped[str] = mapped_column(String(10), nullable=False)
    class_code: Mapped[str] = mapped_column(String(10), nullable=False)


class RunBerth(Base):
    __tablename__ = "run_berths"
    __table_args__ = (UniqueConstraint("run_coach_id", "berth_number"),)
    run_berth_id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    run_coach_id: Mapped[int] = mapped_column(ForeignKey("run_coaches.run_coach_id"), nullable=False)
    berth_number: Mapped[int] = mapped_column(Integer, nullable=False)
    berth_type: Mapped[str] = mapped_column(String(20), nullable=False)


class Booking(Base):
    __tablename__ = "bookings"
    __table_args__ = (
        CheckConstraint("source_sequence < destination_sequence"),
        Index("ix_bookings_legacy_reference_hash", "legacy_booking_reference_hash", unique=True),
        Index("ix_bookings_run_id", "run_id"),
    )
    booking_id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    pnr: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    booking_reference_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    legacy_booking_reference_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    run_id: Mapped[int] = mapped_column(ForeignKey("train_runs.run_id"), nullable=False)
    source_station_id: Mapped[int] = mapped_column(ForeignKey("stations.station_id"), nullable=False)
    destination_station_id: Mapped[int] = mapped_column(ForeignKey("stations.station_id"), nullable=False)
    source_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    destination_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    class_code: Mapped[str] = mapped_column(String(10), nullable=False)
    booking_status: Mapped[str] = mapped_column(String(20), default="CONFIRMED", nullable=False)
    total_fare: Mapped[object] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BookingPassenger(Base):
    __tablename__ = "booking_passengers"
    passenger_id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.booking_id"), nullable=False)
    passenger_name: Mapped[str] = mapped_column(String(100), nullable=False)
    age: Mapped[int | None] = mapped_column(Integer)
    gender: Mapped[str | None] = mapped_column(String(20))
    preference: Mapped[str | None] = mapped_column(String(20))
    passenger_status: Mapped[str] = mapped_column(String(20), default="PENDING", nullable=False)


class Reservation(Base):
    __tablename__ = "reservations"
    __table_args__ = (CheckConstraint("from_sequence < to_sequence"),)
    reservation_id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    passenger_id: Mapped[int] = mapped_column(ForeignKey("booking_passengers.passenger_id"), unique=True, nullable=False)
    run_berth_id: Mapped[int | None] = mapped_column(ForeignKey("run_berths.run_berth_id"))
    reservation_status: Mapped[str] = mapped_column(String(20), nullable=False)
    from_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    to_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    allocated_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BerthOccupancy(Base):
    __tablename__ = "berth_occupancy"
    occupancy_id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    reservation_id: Mapped[int] = mapped_column(ForeignKey("reservations.reservation_id"), unique=True, nullable=False)
    run_berth_id: Mapped[int] = mapped_column(ForeignKey("run_berths.run_berth_id"), nullable=False)
    segment = mapped_column(INT4RANGE, nullable=False)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AdminUser(Base):
    __tablename__ = "admin_users"
    __table_args__ = (
        CheckConstraint("role IN ('ADMIN', 'OPERATIONS', 'VIEWER')", name="ck_admin_users_role"),
    )
    user_id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), default="VIEWER", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_login_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))


class AuditLog(Base):
    __tablename__ = "audit_logs"
    audit_id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("admin_users.user_id"), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(80), nullable=False)
    details: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class BookingEvent(Base):
    """Append-only passenger business events; intentionally excludes PII and credentials."""
    __tablename__ = "booking_events"
    __table_args__ = (
        Index("ix_booking_events_booking_created_at", "booking_id", "created_at"),
        Index("ix_booking_events_created_at", "created_at", "event_id"),
    )
    event_id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.booking_id"), nullable=False)
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(20), default="PASSENGER", nullable=False)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
