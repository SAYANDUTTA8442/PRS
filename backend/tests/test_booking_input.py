import pytest
from pydantic import ValidationError

from app.schemas import BookingCreate


def test_passenger_details_are_normalized():
    payload = BookingCreate(
        source_code="hwh", destination_code="ndls", class_code="sl",
        passengers=[{"name": "  Demo   Passenger ", "age": 24, "gender": "female", "preference": "lb"}],
    )
    passenger = payload.passengers[0]
    assert passenger.name == "Demo Passenger"
    assert passenger.gender == "FEMALE"
    assert passenger.preference == "LB"
    assert payload.class_code == "SL"


@pytest.mark.parametrize("gender", ["UNKNOWN", "M", "123"])
def test_rejects_unsupported_gender(gender):
    with pytest.raises(ValidationError):
        BookingCreate(source_code="HWH", destination_code="NDLS", passengers=[{"name": "Passenger", "gender": gender}])


def test_rejects_unsupported_berth_preference():
    with pytest.raises(ValidationError):
        BookingCreate(source_code="HWH", destination_code="NDLS", passengers=[{"name": "Passenger", "preference": "WINDOW"}])
