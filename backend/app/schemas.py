from datetime import date, datetime, time
from pydantic import BaseModel, ConfigDict, Field, field_validator


class TrainSearchResult(BaseModel):
    run_id: int
    train_number: str
    train_name: str
    journey_date: date
    departure_time: datetime | None = None
    arrival_time: datetime | None = None
    run_status: str = "SCHEDULED"
    model_config = ConfigDict(from_attributes=True)


class CoachAvailabilityResult(BaseModel):
    coach_number: str
    class_code: str
    total_berths: int
    available_berths: int


class AvailabilityResult(BaseModel):
    run_id: int
    class_code: str | None = None
    source_sequence: int
    destination_sequence: int
    total_berths: int
    available_berths: int
    coaches: list[CoachAvailabilityResult]


class PassengerInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    age: int | None = Field(default=None, ge=0, le=120)
    gender: str | None = Field(default=None, max_length=20)
    preference: str | None = Field(default=None, max_length=20)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Passenger name cannot be blank")
        return value

    @field_validator("gender")
    @classmethod
    def validate_gender(cls, value: str | None) -> str | None:
        if value is None or not value.strip(): return None
        normalized = value.strip().upper()
        if normalized not in {"MALE", "FEMALE", "OTHER", "UNDISCLOSED"}: raise ValueError("Unsupported gender")
        return normalized

    @field_validator("preference")
    @classmethod
    def validate_preference(cls, value: str | None) -> str | None:
        if value is None or not value.strip(): return None
        normalized = value.strip().upper()
        normalized = {"SIDE_L": "SL", "SIDE_U": "SU"}.get(normalized, normalized)
        if normalized not in {"ANY", "LB", "MB", "UB", "SL", "SU", "SEAT"}: raise ValueError("Unsupported berth preference")
        return normalized


class BookingCreate(BaseModel):
    source_code: str = Field(min_length=2, max_length=10)
    destination_code: str = Field(min_length=2, max_length=10)
    class_code: str = Field(default="SL", min_length=2, max_length=10)
    passengers: list[PassengerInput] = Field(min_length=1, max_length=6)

    @field_validator("source_code", "destination_code", "class_code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        return value.strip().upper()


class PassengerReservationResult(BaseModel):
    passenger_id: int
    passenger_name: str
    age: int | None = None
    gender: str | None = None
    preference: str | None = None
    status: str
    coach_number: str | None = None
    berth_number: int | None = None
    berth_type: str | None = None


class BookingTicketDetails(BaseModel):
    train_number: str
    train_name: str
    journey_date: date
    source_code: str
    source_name: str
    destination_code: str
    destination_name: str
    source_departure_time: datetime | None = None
    destination_arrival_time: datetime | None = None
    class_code: str
    total_fare: str
    booked_at: datetime | None = None


class BookingResponse(BaseModel):
    pnr: str
    booking_reference: str
    status: str
    run_id: int
    passenger_count: int
    ticket: BookingTicketDetails
    passengers: list[PassengerReservationResult]


class RunStatusResult(BaseModel):
    """Only `run_id` and `run_status` are sent for transitions other than cancellation.

    For a cancellation the counts and timestamp describe the operation that actually
    cancelled the run, including on a replay. They are null when that operation
    predates summary recording.
    """
    run_id: int
    run_status: str
    cancelled_now: bool | None = None
    already_cancelled: bool | None = None
    bookings_cancelled: int | None = None
    passengers_affected: int | None = None
    occupancy_released: int | None = None
    cancelled_at: datetime | None = None


class CancellationResponse(BaseModel):
    pnr: str
    passenger_id: int
    reservation_status: str
    booking_status: str
    booking_reference: str


class AdminLogin(BaseModel):
    username: str = Field(min_length=3, max_length=80)
    password: str = Field(min_length=1, max_length=256)


class AdminUserResult(BaseModel):
    user_id: int
    username: str
    role: str
    is_active: bool
    last_login_at: datetime | None = None
    model_config = ConfigDict(from_attributes=True)


class AdminToken(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: AdminUserResult


class StationCreate(BaseModel):
    station_code: str = Field(min_length=2, max_length=10, pattern=r"^[A-Za-z0-9]+$")
    station_name: str = Field(min_length=2, max_length=150)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)


class StationUpdate(StationCreate):
    is_active: bool


class StationResult(BaseModel):
    station_id: int
    station_code: str
    station_name: str
    city: str | None
    state: str | None
    is_active: bool
    model_config = ConfigDict(from_attributes=True)


class TrainCreate(BaseModel):
    train_number: str = Field(min_length=1, max_length=10, pattern=r"^[A-Za-z0-9]+$")
    train_name: str = Field(min_length=2, max_length=150)
    train_type: str | None = Field(default=None, max_length=50)


class TrainUpdate(TrainCreate):
    is_active: bool


class TrainResult(BaseModel):
    train_id: int
    train_number: str
    train_name: str
    train_type: str | None
    is_active: bool
    model_config = ConfigDict(from_attributes=True)


class RouteStopInput(BaseModel):
    station_id: int = Field(gt=0)
    stop_sequence: int = Field(ge=1)
    arrival_time: time | None = None
    departure_time: time | None = None
    day_offset: int = Field(default=0, ge=0, le=7)


class RouteStopsReplace(BaseModel):
    stops: list[RouteStopInput] = Field(min_length=2, max_length=100)


class TrainRunCreate(BaseModel):
    train_id: int = Field(gt=0)
    journey_date: date


class AdminRunStopResult(BaseModel):
    stop_sequence: int
    station_id: int
    station_code: str
    station_name: str
    arrival_time: datetime | None = None
    departure_time: datetime | None = None


class AdminTrainRunResult(BaseModel):
    run_id: int
    train_id: int
    train_number: str
    train_name: str
    journey_date: date
    run_status: str
    stops: list[AdminRunStopResult]


class RunStatusUpdate(BaseModel):
    run_status: str = Field(pattern=r"^(BOARDING|DEPARTED|ARRIVED|CANCELLED)$")


_SLEEPER = frozenset({"LB", "MB", "UB", "SL", "SU"})
_SEATED = frozenset({"SEAT"})
# Canonical registry: SL = side lower, SU = side upper.
CLASS_BERTH_TYPES = {
    "SL": _SLEEPER, "3A": _SLEEPER, "3E": _SLEEPER,
    "2A": frozenset({"LB", "UB", "SL", "SU"}), "1A": frozenset({"LB", "UB"}),
    "CC": _SEATED, "EC": _SEATED, "2S": _SEATED,
}


class RunCoachCreate(BaseModel):
    coach_number: str = Field(min_length=1, max_length=10, pattern=r"^[A-Za-z0-9-]+$")
    class_code: str = Field(min_length=2, max_length=10, pattern=r"^[A-Za-z0-9]+$")

    @field_validator("class_code")
    @classmethod
    def known_class(cls, value: str) -> str:
        code = value.strip().upper()
        if code not in CLASS_BERTH_TYPES:
            raise ValueError("Unsupported coach class: " + code)
        return code


class BerthLayoutReplace(BaseModel):
    berth_types: list[str] = Field(min_length=1, max_length=100)

    @field_validator("berth_types")
    @classmethod
    def normalize_berth_types(cls, values: list[str]) -> list[str]:
        normalized = [value.strip().upper() for value in values]
        if any(not value for value in normalized):
            raise ValueError("Berth type cannot be blank")
        allowed = {"LB", "MB", "UB", "SL", "SU", "SEAT"}
        invalid = sorted(set(normalized) - allowed)
        if invalid:
            raise ValueError("Unsupported berth types: " + ", ".join(invalid))
        return normalized
