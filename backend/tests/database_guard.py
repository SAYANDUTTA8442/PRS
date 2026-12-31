"""Decide whether TEST_DATABASE_URL is safe for a test run that writes and deletes data.

Nothing here opens a connection. Error messages never quote any part of the URL:
it holds a password, and a mistyped URL can put that password in any field.
"""
import re
from collections.abc import MutableMapping

from sqlalchemy.engine import make_url

# The application installs psycopg 3; plain "postgresql" is SQLAlchemy's alias for
# PostgreSQL. Other drivers resolve connection parameters differently.
ALLOWED_DRIVERS = ("postgresql", "postgresql+psycopg")
SAFE_NAME = re.compile(r"[A-Za-z0-9_-]+_test")


class UnsafeTestDatabase(ValueError):
    pass


def _refusal(reason: str) -> UnsafeTestDatabase:
    return UnsafeTestDatabase(
        f"Refusing to run tests: {reason}. Set TEST_DATABASE_URL to a disposable PostgreSQL "
        "database whose name ends in _test, with no query string."
    )


def validate_test_database_url(value: str | None) -> str:
    """Return the URL unchanged if it can only reach a *_test database."""
    if not value:
        raise _refusal("TEST_DATABASE_URL is not set")
    try:
        url = make_url(value)
    except Exception:
        url = None
    # Raised outside the handler so the parser's error, which may quote the URL,
    # is not attached to this one.
    if url is None or (url.port is not None and not 0 < url.port < 65536) or "@" in (url.host or ""):
        raise _refusal("TEST_DATABASE_URL is malformed")
    if url.drivername not in ALLOWED_DRIVERS:
        raise _refusal("TEST_DATABASE_URL is not a postgresql or postgresql+psycopg URL")
    # SQLAlchemy hands every query parameter to the driver, where it overrides the
    # URL: ?dbname=railprs connects to railprs whatever the path says. No parameter
    # is needed for tests, so none is allowed. The second check also catches blank
    # parameters, which the parser drops, and fragments.
    after_credentials = value.rpartition("@")[2]
    if url.query or "?" in after_credentials or "#" in after_credentials:
        raise _refusal("TEST_DATABASE_URL must not have a query string or fragment")
    # url.database is percent-decoded, which is what the driver receives.
    if not SAFE_NAME.fullmatch(url.database or ""):
        raise _refusal("the database name is missing or does not end in _test")
    return value


def use_test_database(environ: MutableMapping[str, str]) -> None:
    """Point the application at TEST_DATABASE_URL. DATABASE_URL is never a fallback."""
    url = validate_test_database_url(environ.get("TEST_DATABASE_URL"))
    # Settings reads variable names case-insensitively, so on Linux a leftover
    # "database_url" would otherwise win over the value set here.
    for name in [name for name in environ if name.upper() == "DATABASE_URL"]:
        del environ[name]
    environ["DATABASE_URL"] = url
