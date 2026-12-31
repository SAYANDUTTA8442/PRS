"""Create the first administrator from environment variables.

Run after migrations, from backend/:
  ADMIN_BOOTSTRAP_USERNAME and ADMIN_BOOTSTRAP_PASSWORD, then
  python -m app.bootstrap_admin
If the password variable is unset and a terminal is attached, it is prompted for.

Safe to run repeatedly: once an active ADMIN exists, nothing is changed.
"""
import getpass
import os
import sys

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.entities import AdminUser
from app.security import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH, hash_password

USERNAME_MIN_LENGTH, USERNAME_MAX_LENGTH = 3, 80  # same limits as AdminLogin
_LOCK_KEY = 0x5241494C  # serialises concurrent bootstraps on PostgreSQL


def _password() -> str:
    password = os.getenv("ADMIN_BOOTSTRAP_PASSWORD", "")
    if password or not sys.stdin.isatty():
        return password
    password = getpass.getpass("New administrator password: ")
    if getpass.getpass("Repeat password: ") != password:
        raise SystemExit("Passwords do not match.")
    return password


def main():
    username = os.getenv("ADMIN_BOOTSTRAP_USERNAME", "").strip().lower()
    if not username:
        raise SystemExit("Set ADMIN_BOOTSTRAP_USERNAME.")

    db = SessionLocal()
    try:
        if db.get_bind().dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _LOCK_KEY})
        active_admin = db.execute(
            select(AdminUser.username)
            .where(AdminUser.role == "ADMIN", AdminUser.is_active.is_(True))
            .order_by(AdminUser.user_id).limit(1)
        ).scalar_one_or_none()
        if active_admin is not None:
            print(f"An active administrator ('{active_admin}') already exists; nothing was changed.")
            return
        if db.execute(select(AdminUser.user_id).where(AdminUser.username == username)).first():
            raise SystemExit(
                f"Account '{username}' exists but is not an active ADMIN. Bootstrap never modifies "
                "accounts; choose a different ADMIN_BOOTSTRAP_USERNAME."
            )
        if not USERNAME_MIN_LENGTH <= len(username) <= USERNAME_MAX_LENGTH:
            raise SystemExit(
                f"ADMIN_BOOTSTRAP_USERNAME must be {USERNAME_MIN_LENGTH}-{USERNAME_MAX_LENGTH} characters."
            )
        password = _password()
        if not password.strip():
            raise SystemExit("Set ADMIN_BOOTSTRAP_PASSWORD.")
        if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
            raise SystemExit(
                f"Bootstrap password must be {PASSWORD_MIN_LENGTH}-{PASSWORD_MAX_LENGTH} characters."
            )
        db.add(AdminUser(username=username, password_hash=hash_password(password), role="ADMIN"))
        db.commit()
        print(f"Created initial administrator '{username}'.")
        if not settings.jwt_configured:
            print("WARNING: sign-in will fail until JWT_SECRET_KEY has at least 32 characters.", file=sys.stderr)
    except IntegrityError:
        db.rollback()
        raise SystemExit(f"Account '{username}' was created by another process; nothing was changed.") from None
    except SQLAlchemyError as exc:
        # The exception text can carry SQL parameters (including the password hash).
        raise SystemExit(
            f"Database error ({type(exc).__name__}). Check DATABASE_URL, that PostgreSQL is "
            "running, and that 'alembic upgrade head' has been applied."
        ) from None
    finally:
        db.close()


if __name__ == "__main__":
    main()
