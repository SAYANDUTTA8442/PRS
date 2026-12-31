"""Run-cancellation reporting, concurrency and rollback against real PostgreSQL."""
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, text

import app.main as main_module
from app.api.v1.admin import transition_run_status
from app.core.config import settings
from app.core.database import SessionLocal
from app.main import app
from app.models.entities import (
    AdminUser, AuditLog, BerthOccupancy, Booking, BookingEvent, BookingPassenger,
    Reservation, RunBerth, RunCoach, TrainRun,
)
from app.schemas import BookingCreate, RunStatusUpdate
from app.security import create_access_token
from app.services.reservation_service import InvalidJourney, cancel_passenger, create_booking
from test_postgres_integration import postgres_scenario  # noqa: F401  (fixture)

client = TestClient(app)


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret_key", "test-only-secret-key-with-more-than-32-characters")
    monkeypatch.setattr(main_module, "rate_limit_policy", lambda method, path: None)


@pytest.fixture
def scenario(postgres_scenario):
    """The shared one-berth run, widened to eight berths."""
    with SessionLocal() as db:
        coach_id = db.scalar(select(RunCoach.run_coach_id).where(RunCoach.run_id == postgres_scenario["run_id"]))
        db.add_all([RunBerth(run_coach_id=coach_id, berth_number=n, berth_type="LB") for n in range(2, 9)])
        db.commit()
    return postgres_scenario


@pytest.fixture
def admins():
    created = []

    def make(role="ADMIN"):
        with SessionLocal() as db:
            user = AdminUser(username=f"cxl-{uuid4().hex[:12]}", role=role, is_active=True,
                             password_hash="unused")
            db.add(user)
            db.commit()
            created.append(user.user_id)
            return user

    yield make
    with SessionLocal() as db:
        db.execute(delete(AuditLog).where(AuditLog.actor_user_id.in_(created)))
        db.execute(delete(AdminUser).where(AdminUser.user_id.in_(created)))
        db.commit()


def auth(user):
    return {"Authorization": f"Bearer {create_access_token(str(user.user_id), user.role)}"}


def request_body(scenario, names):
    return {"source_code": scenario["source_code"], "destination_code": scenario["destination_code"],
            "class_code": "SL", "passengers": [{"name": name} for name in names]}


def book(scenario, *names):
    with SessionLocal() as db:
        return create_booking(db, scenario["run_id"], BookingCreate(**request_body(scenario, names or ["One"])),
                              uuid4().hex)


def cancel_one(booked, index=0):
    with SessionLocal() as db:
        return cancel_passenger(db, booked["pnr"], booked["passengers"][index]["passenger_id"])


def cancel_run(run_id, user):
    return client.patch(f"/api/v1/admin/runs/{run_id}/status", headers=auth(user),
                        json={"run_status": "CANCELLED"})


def state(run_id):
    with SessionLocal() as db:
        bookings = select(Booking.booking_id).where(Booking.run_id == run_id)
        passengers = select(BookingPassenger.passenger_id).where(BookingPassenger.booking_id.in_(bookings))
        coaches = select(RunCoach.run_coach_id).where(RunCoach.run_id == run_id)
        berths = select(RunBerth.run_berth_id).where(RunBerth.run_coach_id.in_(coaches))
        return {
            "run": db.get(TrainRun, run_id).run_status,
            "bookings": sorted(db.scalars(select(Booking.booking_status).where(Booking.run_id == run_id))),
            "passengers": sorted(db.scalars(select(BookingPassenger.passenger_status)
                                            .where(BookingPassenger.booking_id.in_(bookings)))),
            "reservations": sorted(db.scalars(select(Reservation.reservation_status)
                                              .where(Reservation.passenger_id.in_(passengers)))),
            "occupancy": db.scalar(select(func.count()).select_from(BerthOccupancy)
                                   .where(BerthOccupancy.run_berth_id.in_(berths))),
            "admin_events": db.scalar(select(func.count()).select_from(BookingEvent).where(
                BookingEvent.booking_id.in_(bookings), BookingEvent.actor_type == "ADMIN")),
            "audits": db.scalar(select(func.count()).select_from(AuditLog).where(
                AuditLog.action == "TRANSITION_RUN", AuditLog.entity_id == str(run_id))),
        }


def counts(body):
    return body["bookings_cancelled"], body["passengers_affected"], body["occupancy_released"]


def assert_fully_cancelled(run_id):
    now = state(run_id)
    assert now["run"] == "CANCELLED" and now["occupancy"] == 0 and now["audits"] == 1
    for key in ("bookings", "passengers", "reservations"):
        assert set(now[key]) <= {"CANCELLED"}, key


# --- Reporting -----------------------------------------------------------------

@pytest.mark.parametrize("parties,expected", [
    ([], (0, 0, 0)),
    ([["A"]], (1, 1, 1)),
    ([["A", "B"], ["C"], ["D", "E", "F"]], (3, 6, 6)),
], ids=["no-bookings", "one-booking", "several-bookings"])
def test_new_cancellation_reports_transaction_counts(scenario, admins, parties, expected):
    for names in parties:
        book(scenario, *names)
    response = cancel_run(scenario["run_id"], admins())
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"run_id", "run_status", "cancelled_now", "already_cancelled", "bookings_cancelled",
                         "passengers_affected", "occupancy_released", "cancelled_at"}
    assert (body["cancelled_now"], body["already_cancelled"]) == (True, False)
    assert counts(body) == expected and body["cancelled_at"]
    assert_fully_cancelled(scenario["run_id"])


def test_mixed_states_count_only_what_this_operation_changed(scenario, admins):
    cancel_one(book(scenario, "Gone"))          # booking already CANCELLED
    cancel_one(book(scenario, "Left", "Stays"))  # PARTIALLY_CANCELLED
    book(scenario, "Confirmed")
    assert state(scenario["run_id"])["bookings"] == ["CANCELLED", "CONFIRMED", "PARTIALLY_CANCELLED"]

    body = cancel_run(scenario["run_id"], admins()).json()

    assert counts(body) == (2, 2, 2)
    assert_fully_cancelled(scenario["run_id"])
    assert state(scenario["run_id"])["admin_events"] == 2


@pytest.mark.parametrize("role", ["ADMIN", "OPERATIONS"])
def test_replay_returns_the_original_summary_without_new_effects(scenario, admins, role):
    book(scenario, "A", "B")
    first = cancel_run(scenario["run_id"], admins()).json()
    after_first = state(scenario["run_id"])

    for _ in range(2):
        replay = cancel_run(scenario["run_id"], admins(role)).json()
        assert replay == {**first, "cancelled_now": False, "already_cancelled": True}

    assert state(scenario["run_id"]) == after_first
    assert after_first["admin_events"] == 1 and after_first["audits"] == 1


def test_cancellation_recorded_before_this_release_reports_unknown_counts(scenario, admins):
    """Older audit rows hold only the transition. Unknown must not be reported as zero."""
    admin = admins()
    with SessionLocal() as db:
        db.get(TrainRun, scenario["run_id"]).run_status = "CANCELLED"
        db.add(AuditLog(actor_user_id=admin.user_id, action="TRANSITION_RUN", entity_type="TRAIN_RUN",
                        entity_id=str(scenario["run_id"]), details={"from": "SCHEDULED", "to": "CANCELLED"}))
        db.commit()

    body = cancel_run(scenario["run_id"], admin).json()

    assert body["already_cancelled"] is True and counts(body) == (None, None, None)
    assert body["cancelled_at"]


def test_cancelled_run_without_a_cancellation_audit_record_invents_nothing(scenario, admins):
    admin = admins()
    book(scenario, "A", "B")
    assert cancel_run(scenario["run_id"], admin).json()["cancelled_now"] is True
    with SessionLocal() as db:
        # Lose the cancellation record. Bookings and events remain, plus an audit row
        # for a different transition of this run, which must not supply a timestamp.
        db.execute(delete(AuditLog).where(AuditLog.entity_id == str(scenario["run_id"])))
        db.add(AuditLog(actor_user_id=admin.user_id, action="TRANSITION_RUN", entity_type="TRAIN_RUN",
                        entity_id=str(scenario["run_id"]), details={"from": "SCHEDULED", "to": "BOARDING"}))
        db.commit()
    before = state(scenario["run_id"])

    for _ in range(2):
        response = cancel_run(scenario["run_id"], admin)
        assert response.status_code == 200
        assert response.json() == {
            "run_id": scenario["run_id"], "run_status": "CANCELLED",
            "cancelled_now": False, "already_cancelled": True,
            "bookings_cancelled": None, "passengers_affected": None, "occupancy_released": None,
            "cancelled_at": None,
        }
        assert state(scenario["run_id"]) == before


def test_partially_recorded_summary_is_returned_as_recorded(scenario, admins):
    admin = admins()
    with SessionLocal() as db:
        db.get(TrainRun, scenario["run_id"]).run_status = "CANCELLED"
        db.add(AuditLog(actor_user_id=admin.user_id, action="TRANSITION_RUN", entity_type="TRAIN_RUN",
                        entity_id=str(scenario["run_id"]),
                        details={"from": "SCHEDULED", "to": "CANCELLED", "bookings_cancelled": 2}))
        db.commit()

    assert counts(cancel_run(scenario["run_id"], admin).json()) == (2, None, None)


def test_non_cancellation_transitions_keep_their_response_shape(scenario, admins):
    response = client.patch(f"/api/v1/admin/runs/{scenario['run_id']}/status", headers=auth(admins()),
                            json={"run_status": "BOARDING"})
    assert response.json() == {"run_id": scenario["run_id"], "run_status": "BOARDING"}


def test_only_admin_and_operations_may_cancel(scenario, admins):
    book(scenario)
    before = state(scenario["run_id"])
    url = f"/api/v1/admin/runs/{scenario['run_id']}/status"
    body = {"run_status": "CANCELLED"}

    assert client.patch(url, json=body).status_code == 401
    assert client.patch(url, json=body, headers={"Authorization": "Bearer RPRS-" + "A" * 32}).status_code == 401
    assert cancel_run(scenario["run_id"], admins("VIEWER")).status_code == 403
    assert state(scenario["run_id"]) == before


# --- Public contracts the frontend depends on ----------------------------------

def test_booking_responses_expose_run_id_over_http(scenario):
    created = client.post(f"/api/v1/runs/{scenario['run_id']}/bookings", headers={"Idempotency-Key": uuid4().hex},
                          json=request_body(scenario, ["Contract"]))
    assert created.status_code == 201
    assert created.json()["run_id"] == scenario["run_id"]
    fetched = client.get(f"/api/v1/bookings/{created.json()['pnr']}",
                         headers={"X-Booking-Reference": created.json()["booking_reference"]})
    assert fetched.json()["run_id"] == scenario["run_id"]


@pytest.mark.parametrize("target", ["CANCELLED", "BOARDING"])
def test_unbookable_availability_names_the_run_status(scenario, admins, target):
    client.patch(f"/api/v1/admin/runs/{scenario['run_id']}/status", headers=auth(admins()),
                 json={"run_status": target})
    response = client.get(f"/api/v1/runs/{scenario['run_id']}/availability",
                          params={"from_code": scenario["source_code"], "to_code": scenario["destination_code"]})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "RUN_NOT_BOOKABLE"
    assert response.json()["detail"]["run_status"] == target


# --- Concurrency ---------------------------------------------------------------

def wait_for_blocked(expected):
    """Poll PostgreSQL itself until `expected` backends are waiting on a lock."""
    deadline = time.monotonic() + 15
    with SessionLocal() as db:
        while time.monotonic() < deadline:
            waiting = db.scalar(text("select count(*) from pg_stat_activity "
                                     "where datname = current_database() and wait_event_type = 'Lock'"))
            db.rollback()  # pg_stat_activity is snapshotted per transaction
            if waiting >= expected:
                return
            time.sleep(0.02)
    raise AssertionError(f"only {waiting} of {expected} sessions reached the run lock")


@contextmanager
def queued_on_run_lock(run_id, *operations):
    """Hold the run lock, queue the operations behind it in order, then release."""
    holder = SessionLocal()
    with ThreadPoolExecutor(max_workers=len(operations)) as pool:
        try:
            holder.execute(select(TrainRun).where(TrainRun.run_id == run_id).with_for_update())
            futures = []
            for position, operation in enumerate(operations, start=1):
                futures.append(pool.submit(operation))
                wait_for_blocked(position)
            holder.rollback()
            yield futures
        finally:
            holder.close()


def admin_cancel(run_id, user):
    def operation():
        with SessionLocal() as db:
            return transition_run_status(run_id, RunStatusUpdate(run_status="CANCELLED"), db, user)
    return operation


@pytest.mark.parametrize("booking_first", [True, False], ids=["booking-wins", "cancel-wins"])
def test_booking_racing_run_cancellation(scenario, admins, booking_first):
    def booking():
        try:
            return book(scenario, "Racer")
        except InvalidJourney:
            return None

    cancel = admin_cancel(scenario["run_id"], admins())
    ordered = (booking, cancel) if booking_first else (cancel, booking)
    with queued_on_run_lock(scenario["run_id"], *ordered) as futures:
        results = [future.result(timeout=20) for future in futures]

    booked, summary = results if booking_first else results[::-1]
    assert (booked is not None) is booking_first
    assert counts(summary) == ((1, 1, 1) if booking_first else (0, 0, 0))
    assert_fully_cancelled(scenario["run_id"])


def test_two_administrators_cancelling_at_once(scenario, admins):
    book(scenario, "A", "B")
    with queued_on_run_lock(scenario["run_id"], admin_cancel(scenario["run_id"], admins()),
                            admin_cancel(scenario["run_id"], admins())) as futures:
        first, second = [future.result(timeout=20) for future in futures]

    assert first["cancelled_now"] and second["already_cancelled"]
    assert counts(first) == counts(second) == (1, 2, 2)
    assert_fully_cancelled(scenario["run_id"])
    assert state(scenario["run_id"])["admin_events"] == 1


@pytest.mark.parametrize("passenger_first", [True, False], ids=["passenger-wins", "admin-wins"])
def test_passenger_cancellation_racing_run_cancellation(scenario, admins, passenger_first):
    booked = book(scenario, "Only")
    passenger = lambda: cancel_one(booked)  # noqa: E731
    cancel = admin_cancel(scenario["run_id"], admins())
    ordered = (passenger, cancel) if passenger_first else (cancel, passenger)
    with queued_on_run_lock(scenario["run_id"], *ordered) as futures:
        results = [future.result(timeout=20) for future in futures]

    mine, summary = results if passenger_first else results[::-1]
    assert mine["booking_status"] == "CANCELLED"
    assert counts(summary) == ((0, 0, 0) if passenger_first else (1, 1, 1))
    assert_fully_cancelled(scenario["run_id"])
    with SessionLocal() as db:
        events = db.scalars(select(BookingEvent.event_type).join(Booking).where(
            Booking.pnr == booked["pnr"], BookingEvent.event_type == "BOOKING_CANCELLED")).all()
    assert len(events) == 1


def test_many_concurrent_repeats_cancel_once(scenario, admins):
    book(scenario, "A", "B", "C")
    admin = admins()
    with queued_on_run_lock(scenario["run_id"], *[admin_cancel(scenario["run_id"], admin)] * 6) as futures:
        results = [future.result(timeout=20) for future in futures]

    assert [result["cancelled_now"] for result in results].count(True) == 1
    assert {counts(result) for result in results} == {(1, 3, 3)}
    assert_fully_cancelled(scenario["run_id"])
    assert state(scenario["run_id"])["admin_events"] == 1


# --- Rollback ------------------------------------------------------------------

def test_failure_after_every_write_rolls_the_whole_cancellation_back(scenario, admins, monkeypatch):
    book(scenario, "A", "B")
    admin = admins()
    before = state(scenario["run_id"])
    seen = {}
    with SessionLocal() as db:
        def fail_instead_of_commit():
            db.flush()  # booking events and the audit row reach PostgreSQL too
            seen["occupancy"] = db.scalar(select(func.count()).select_from(BerthOccupancy).join(RunBerth).join(RunCoach)
                                          .where(RunCoach.run_id == scenario["run_id"]))
            seen["audits"] = db.scalar(select(func.count()).select_from(AuditLog)
                                       .where(AuditLog.entity_id == str(scenario["run_id"])))
            raise RuntimeError("injected failure")

        monkeypatch.setattr(db, "commit", fail_instead_of_commit)
        with pytest.raises(RuntimeError, match="injected failure"):
            transition_run_status(scenario["run_id"], RunStatusUpdate(run_status="CANCELLED"), db, admin)

    assert seen == {"occupancy": 0, "audits": 1}  # the writes really happened first
    assert state(scenario["run_id"]) == before
    assert before["run"] == "SCHEDULED" and before["occupancy"] == 2 and before["audits"] == 0


def test_failed_cancellation_over_http_leaks_nothing_and_can_be_retried(scenario, admins, monkeypatch):
    book(scenario, "Sensitive Name")
    admin = admins()
    before = state(scenario["run_id"])

    def explode(*args, **kwargs):
        raise RuntimeError("SELECT secret FROM internal_table")

    with monkeypatch.context() as patch:
        patch.setattr("app.api.v1.admin.record_audit", explode)
        failed = cancel_run(scenario["run_id"], admin)
    assert failed.status_code == 500
    assert failed.json() == {"detail": {"code": "INTERNAL_ERROR", "message": "Internal server error."}}
    assert state(scenario["run_id"]) == before

    retried = cancel_run(scenario["run_id"], admin)
    assert retried.json()["cancelled_now"] is True and counts(retried.json()) == (1, 1, 1)
    assert "Sensitive Name" not in retried.text
