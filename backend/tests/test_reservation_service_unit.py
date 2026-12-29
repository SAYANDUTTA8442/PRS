from app.services.reservation_service import _request_hash, _new_pnr
from app.schemas import BookingCreate


def test_pnr_is_ten_digits():
    value = _new_pnr()
    assert len(value) == 10
    assert value.isdigit()


def test_request_hash_is_stable_for_same_payload():
    payload = BookingCreate(
        source_code="hwh",
        destination_code="ndls",
        class_code="sl",
        passengers=[{"name": "Passenger One", "age": 24}],
    )
    assert _request_hash(payload, run_id=101) == _request_hash(payload, run_id=101)


def test_request_hash_changes_for_different_payload():
    first = BookingCreate(
        source_code="HWH", destination_code="NDLS", passengers=[{"name": "A"}]
    )
    second = BookingCreate(
        source_code="HWH", destination_code="NDLS", passengers=[{"name": "B"}]
    )
    assert _request_hash(first, run_id=101) != _request_hash(second, run_id=101)


def test_request_hash_includes_train_run():
    payload = BookingCreate(
        source_code="HWH", destination_code="NDLS", passengers=[{"name": "A"}]
    )
    assert _request_hash(payload, run_id=101) != _request_hash(payload, run_id=202)
