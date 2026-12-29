from datetime import date
from pydantic import BaseModel, ConfigDict, Field, field_validator


class TrainSearchResult(BaseModel):
    run_id: int
    train_number: str
    train_name: str
    journey_date: date
    model_config = ConfigDict(from_attributes=True)


class AvailabilityResult(BaseModel):
    run_id: int
    class_code: str
    source_sequence: int
    destination_sequence: int
    total_berths: int
    available_berths: int


class PassengerInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    age: int | None = Field(default=None, ge=0, le=120)
    gender: str | None = Field(default=None, max_length=20)
    preference: str | None = Field(default=None, max_length=20)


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
    status: str
    coach_number: str | None = None
    berth_number: int | None = None
    berth_type: str | None = None


class BookingResponse(BaseModel):
    pnr: str
    status: str
    passenger_count: int
    passengers: list[PassengerReservationResult]


class CancellationResponse(BaseModel):
    pnr: str
    passenger_id: int
    reservation_status: str
    booking_status: str
