"""The test database guard. No test here needs, or opens, a database connection."""
import os
import subprocess
import sys
import traceback
from pathlib import Path

import psycopg
import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from database_guard import UnsafeTestDatabase, use_test_database, validate_test_database_url

SECRET = "S3cretSentinel"
SERVER = f"postgresql+psycopg://railprs:{SECRET}@localhost:5432"
SAFE = f"{SERVER}/railprs_test"


@pytest.mark.parametrize("url", [
    SAFE,
    f"postgresql://railprs:{SECRET}@localhost:5432/railprs_test",
    f"{SERVER}/railprs_e2e_test",
    f"{SERVER}/railprs-ci_test",
    f"{SERVER}/railprs%5Ftest",
    f"postgresql+psycopg://railprs:{SECRET}@[::1]:5432/railprs_test",
    "postgresql+psycopg://railprs:p%40ss%3F%23@localhost/railprs_test",
    "postgresql+psycopg://railprs:pa?ss#@localhost/railprs_test",
], ids=["psycopg", "plain postgresql", "e2e name", "hyphenated name", "encoded underscore",
        "ipv6 host", "encoded password", "punctuation in password"])
def test_valid_test_database_is_accepted(url):
    assert validate_test_database_url(url) == url


@pytest.mark.parametrize("url", [
    SAFE,
    f"{SERVER}/railprs%5Ftest",
    f"postgresql://railprs:{SECRET}@localhost/railprs_test",
], ids=["psycopg", "encoded underscore", "plain postgresql"])
def test_driver_receives_the_validated_database_name(url):
    engine = create_engine(validate_test_database_url(url))
    _, parameters = engine.dialect.create_connect_args(engine.url)
    conninfo = psycopg.conninfo.make_conninfo(**{k: v for k, v in parameters.items() if k != "context"})
    assert psycopg.conninfo.conninfo_to_dict(conninfo)["dbname"] == make_url(url).database
    assert make_url(url).database.endswith("_test")


REJECTED = {
    "development database": f"{SERVER}/railprs",
    "development database, dev suffix": f"{SERVER}/railprs_dev",
    "demo database": f"{SERVER}/railprs_demo",
    "suffix only": f"{SERVER}/_test",
    "suffix in the middle": f"{SERVER}/railprs_test_copy",
    "suffix without underscore": f"{SERVER}/railprstest",
    "wrong case": f"{SERVER}/railprs_TEST",
    "extra path segment": f"{SERVER}/railprs/x_test",
    "encoded path segment": f"{SERVER}/railprs%2Fx_test",
    "encoded conninfo in name": f"{SERVER}/dbname%3Drailprs_test",
    "encoded space in name": f"{SERVER}/railprs%20x_test",
    "trailing newline": f"{SAFE}\n",
    "trailing slash": f"{SAFE}/",
    "no database": SERVER,
    "empty database": f"{SERVER}/",
    "dbname override": f"{SAFE}?dbname=railprs",
    "dbname override, encoded key": f"{SAFE}?db%6Eame=railprs",
    "dbname override on an unsafe path": f"{SERVER}/railprs?dbname=railprs_test",
    "database parameter": f"{SAFE}?database=railprs",
    "repeated dbname": f"{SAFE}?dbname=railprs_test&dbname=railprs",
    "dbname and database": f"{SAFE}?dbname=railprs_test&database=railprs",
    "matching dbname": f"{SAFE}?dbname=railprs_test",
    "blank dbname": f"{SAFE}?dbname=",
    "bare question mark": f"{SAFE}?",
    "service file": f"{SAFE}?service=railprs",
    "options": f"{SAFE}?options=-c%20search_path%3Dpublic",
    "harmless-looking parameter": f"{SAFE}?sslmode=require",
    "query ending in the suffix": f"{SERVER}/railprs?application_name=/x_test",
    "query containing @": f"{SERVER}/railprs?application_name=@h/x_test",
    "fragment": f"{SAFE}#x",
    "sqlite file": "sqlite:///railprs_test",
    "sqlite memory": "sqlite://",
    "mysql": f"mysql://railprs:{SECRET}@localhost/railprs_test",
    "other PostgreSQL driver": f"postgresql+asyncpg://railprs:{SECRET}@localhost/railprs_test",
    "postgres alias unknown to SQLAlchemy": f"postgres://railprs:{SECRET}@localhost/railprs_test",
    "not a URL": f"{SECRET}_test",
    "libpq keyword string": f"host=localhost password={SECRET} dbname=railprs_test",
    "missing scheme": f"railprs:{SECRET}@localhost/railprs_test",
    "leading space": f" {SAFE}",
    "non-numeric port": f"postgresql://railprs@localhost:{SECRET}/railprs_test",
    "port out of range": f"postgresql://railprs:{SECRET}@localhost:70000/railprs_test",
    "unencoded @ in password": f"postgresql://railprs:a@{SECRET}@localhost/railprs_test",
}


@pytest.mark.parametrize("url", list(REJECTED.values()), ids=list(REJECTED))
def test_unsafe_url_is_rejected_without_exposing_the_password(url):
    with pytest.raises(UnsafeTestDatabase) as error:
        validate_test_database_url(url)
    report = "".join(traceback.format_exception(error.value))
    assert SECRET not in report + repr(error.value)
    assert error.value.__context__ is None


@pytest.mark.parametrize("value", [None, ""])
def test_missing_configuration_is_rejected(value):
    with pytest.raises(UnsafeTestDatabase, match="is not set"):
        validate_test_database_url(value)


def test_database_url_is_never_a_fallback():
    environ = {"DATABASE_URL": SAFE}
    with pytest.raises(UnsafeTestDatabase, match="is not set"):
        use_test_database(environ)
    assert environ == {"DATABASE_URL": SAFE}


def test_every_spelling_of_database_url_is_replaced():
    demo = f"{SERVER}/railprs"
    environ = {"TEST_DATABASE_URL": SAFE, "DATABASE_URL": demo, "database_url": demo, "Database_Url": demo}
    use_test_database(environ)
    assert environ == {"TEST_DATABASE_URL": SAFE, "DATABASE_URL": SAFE}


def test_validation_never_connects(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("validation tried to connect")

    monkeypatch.setattr(psycopg, "connect", forbidden)
    monkeypatch.setattr(psycopg.Connection, "connect", forbidden)
    monkeypatch.setattr("socket.socket.connect", forbidden)
    monkeypatch.setattr("socket.getaddrinfo", forbidden)
    validate_test_database_url(SAFE)
    for url in REJECTED.values():
        with pytest.raises(UnsafeTestDatabase):
            validate_test_database_url(url)


@pytest.mark.parametrize("url", [
    None,
    f"{SERVER}/railprs",
    f"{SAFE}?dbname=railprs",
    f"postgresql://railprs@localhost:{SECRET}/railprs_test",
], ids=["missing", "development database", "dbname override", "malformed"])
def test_pytest_refuses_to_start_and_prints_no_password(url):
    """End to end through conftest.py, with the most verbose traceback settings."""
    backend = Path(__file__).resolve().parents[1]
    env = {name: value for name, value in os.environ.items() if name.upper() != "TEST_DATABASE_URL"}
    env["DATABASE_URL"] = SAFE  # must not be used as a fallback
    if url is not None:
        env["TEST_DATABASE_URL"] = url
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "--showlocals", "--full-trace",
         "-p", "no:cacheprovider", "tests/test_health.py"],
        cwd=backend, env=env, capture_output=True, text=True, timeout=120,
    )
    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "Refusing to run tests" in output
    assert SECRET not in output
