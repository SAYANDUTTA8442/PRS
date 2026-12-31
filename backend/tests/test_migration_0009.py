"""Upgrade a populated pre-0009 database. Needs a PostgreSQL role with CREATEDB."""
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, inspect, make_url, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.entities import Booking
from app.schemas import BookingCreate
from app.services.reservation_service import (
    ReferenceUnavailable, _request_hash, authenticate_booking_reference, create_booking,
)


@pytest.fixture
def scratch_url():
    name = f"migration_{uuid4().hex[:10]}"
    admin = create_engine(settings.database_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f"CREATE DATABASE {name}"))
    try:
        yield make_url(settings.database_url).set(database=name).render_as_string(hide_password=False)
    finally:
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        admin.dispose()


def _alembic(url, revision):
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", revision], check=True,
                   cwd=Path(__file__).resolve().parents[1],
                   env={**os.environ, "DATABASE_URL": url})


def test_populated_database_upgrades(scratch_url):
    _alembic(scratch_url, "0008_query_indexes")
    engine = create_engine(scratch_url)
    payload = BookingCreate(source_code="AAA", destination_code="BBB", passengers=[{"name": "A"}])
    key, reference = str(uuid4()), f"RPRS-{uuid4().hex.upper()}"
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO stations (station_id, station_code, station_name) OVERRIDING SYSTEM VALUE VALUES (1,'AAA','A'),(2,'BBB','B')"))
        connection.execute(text("INSERT INTO trains (train_id, train_number, train_name) OVERRIDING SYSTEM VALUE VALUES (1,'1','T')"))
        connection.execute(text("INSERT INTO train_runs (run_id, train_id, journey_date) OVERRIDING SYSTEM VALUE VALUES (1,1,'2030-01-01')"))
        connection.execute(text("""
            INSERT INTO bookings (pnr, booking_reference, idempotency_key, request_hash, run_id,
                source_station_id, destination_station_id, source_sequence, destination_sequence,
                class_code, booking_status)
            VALUES ('1234567890', :ref, :key, :hash, 1, 1, 2, 1, 2, 'SL', 'CONFIRMED')"""),
            {"ref": reference, "key": key, "hash": _request_hash(payload, 1)})

    _alembic(scratch_url, "head")

    columns = {column["name"] for column in inspect(engine).get_columns("bookings")}
    assert "booking_reference" not in columns
    with Session(engine, expire_on_commit=False) as db:
        booking = db.query(Booking).one()
        assert len(booking.booking_reference_hash) == 64
        assert authenticate_booking_reference(db, booking, reference) == reference
    with Session(engine) as db:
        with pytest.raises(ReferenceUnavailable) as error:
            create_booking(db, 1, payload, key)
        assert error.value.pnr == "1234567890"
    engine.dispose()
