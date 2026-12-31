from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import logging
from typing import Any

import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError

from app.core.config import settings

_password_hash = PasswordHash.recommended()
logger = logging.getLogger("rail_prs.security")

PASSWORD_MIN_LENGTH, PASSWORD_MAX_LENGTH = 12, 256  # maximum matches AdminLogin
# Verified when a username does not exist, so both failures cost one Argon2 check.
_DUMMY_HASH = _password_hash.hash("no-account-has-this-password")


class AuthNotConfigured(RuntimeError):
    """The server cannot sign or verify tokens; never fall back to a default key."""


def _jwt_key() -> str:
    if not settings.jwt_configured:
        raise AuthNotConfigured("JWT_SECRET_KEY must contain at least 32 characters.")
    return settings.jwt_secret_key


def hash_password(password: str) -> str:
    if len(password) < PASSWORD_MIN_LENGTH:
        raise ValueError("Password must contain at least 12 characters.")
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hash.verify(password, password_hash)
    except UnknownHashError:
        logger.error("Stored administrator password hash has an unsupported format")
        return False
    except (ValueError, TypeError):
        return False


def reject_unknown_user(password: str) -> None:
    _password_hash.verify(password, _DUMMY_HASH)


def create_access_token(subject: str, role: str) -> str:
    key = _jwt_key()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": subject,
        "role": role,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
        "iss": "rail-prs",
        "aud": "rail-prs-admin",
    }
    return jwt.encode(payload, key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    return jwt.decode(
        token,
        _jwt_key(),
        algorithms=[settings.jwt_algorithm],
        issuer="rail-prs",
        audience="rail-prs-admin",
        options={"require": ["sub", "exp", "iat", "iss", "aud"]},
    )


def derive_booking_reference(idempotency_key: str, request_hash: str) -> str:
    """Re-creatable by the server for retries, but not from a database dump alone."""
    token = legacy_booking_reference_digest(f"issue:v1:{idempotency_key}:{request_hash}")
    return "RPRS-" + token[:32].upper()


def booking_reference_digest(reference: str) -> str:
    """Keyed verifier for an active booking reference."""
    return legacy_booking_reference_digest(f"current:v1:{reference}")


def legacy_booking_reference_digest(reference: str) -> str:
    """Return a keyed verifier for a pre-v0.9.3 reference.

    The pepper must remain stable until every legacy reference has been upgraded.
    A plain SHA-256 digest would allow offline enumeration of the old 40-bit space.
    """
    pepper = settings.booking_reference_pepper or settings.jwt_secret_key
    if len(pepper) < 32:
        raise RuntimeError(
            "Set BOOKING_REFERENCE_PEPPER (32+ characters) before applying migration 0007."
        )
    return hmac.new(
        pepper.encode("utf-8"),
        reference.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
