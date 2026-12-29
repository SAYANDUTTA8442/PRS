from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from typing import Any

import jwt
from pwdlib import PasswordHash

from app.core.config import settings

_password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError("Password must contain at least 12 characters.")
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hash.verify(password, password_hash)
    except (ValueError, TypeError):
        return False


def create_access_token(subject: str, role: str) -> str:
    if len(settings.jwt_secret_key) < 32:
        raise RuntimeError("JWT_SECRET_KEY must contain at least 32 characters.")
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": subject,
        "role": role,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
        "iss": "rail-prs",
        "aud": "rail-prs-admin",
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    if len(settings.jwt_secret_key) < 32:
        raise RuntimeError("JWT_SECRET_KEY must contain at least 32 characters.")
    return jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
        issuer="rail-prs",
        audience="rail-prs-admin",
        options={"require": ["sub", "exp", "iat", "iss", "aud"]},
    )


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
