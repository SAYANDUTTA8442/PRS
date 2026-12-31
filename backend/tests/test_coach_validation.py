import pytest
from pydantic import ValidationError

from app.schemas import CLASS_BERTH_TYPES, BerthLayoutReplace, RunCoachCreate


def test_default_sleeper_layout_is_valid():
    layout = BerthLayoutReplace(berth_types="LB,MB,UB,LB,MB,UB,SL,SU".split(",")).berth_types
    assert set(layout) <= CLASS_BERTH_TYPES["SL"]


@pytest.mark.parametrize("bad", ["SIDE_L", "XX"])
def test_invalid_berth_rejected(bad):
    with pytest.raises(ValidationError):
        BerthLayoutReplace(berth_types=[bad])


def test_coach_class_registry():
    assert RunCoachCreate(coach_number="S1", class_code="sl").class_code == "SL"
    with pytest.raises(ValidationError):
        RunCoachCreate(coach_number="Z1", class_code="ZZ")


@pytest.mark.parametrize("given,expected", [("SIDE_L", "SL"), ("side_u", "SU"), ("SL", "SL")])
def test_legacy_preference_is_normalized(given, expected):
    from app.schemas import PassengerInput
    person = PassengerInput(name="Test User", age=30, gender="FEMALE", preference=given)
    assert person.preference == expected
