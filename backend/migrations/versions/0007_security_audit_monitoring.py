"""Upgrade legacy booking references and add passenger business-event audit."""
import hashlib
import hmac
import secrets

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from app.core.config import settings

revision = "0007_security_audit_monitoring"
down_revision = "0006_booking_access_reference"
branch_labels = None
depends_on = None


def upgrade():
    pepper = settings.booking_reference_pepper or settings.jwt_secret_key
    if len(pepper) < 32:
        raise RuntimeError(
            "Set BOOKING_REFERENCE_PEPPER (32+ random characters) before applying migration 0007. "
            "Keep it stable until all legacy references have been upgraded."
        )

    op.add_column(
        "bookings",
        sa.Column("legacy_booking_reference_hash", sa.String(length=64), nullable=True),
    )
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT booking_id, booking_reference FROM bookings "
            "WHERE length(booking_reference) <= 20 ORDER BY booking_id"
        )
    ).all()
    for booking_id, old_reference in rows:
        # A keyed verifier prevents offline guessing of the old 40-bit reference space.
        verifier = hmac.new(
            pepper.encode("utf-8"),
            old_reference.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        replacement = "RPRS-" + secrets.token_hex(16).upper()
        bind.execute(
            sa.text(
                "UPDATE bookings SET booking_reference = :replacement, "
                "legacy_booking_reference_hash = :verifier WHERE booking_id = :booking_id"
            ),
            {"replacement": replacement, "verifier": verifier, "booking_id": booking_id},
        )
    op.create_index(
        "ix_bookings_legacy_reference_hash",
        "bookings",
        ["legacy_booking_reference_hash"],
        unique=True,
    )

    op.create_table(
        "booking_events",
        sa.Column("event_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("booking_id", sa.BigInteger(), sa.ForeignKey("bookings.booking_id"), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("actor_type", sa.String(length=20), nullable=False, server_default="PASSENGER"),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index(
        "ix_booking_events_booking_created_at",
        "booking_events",
        ["booking_id", "created_at"],
        unique=False,
    )


def downgrade():
    op.drop_index("ix_booking_events_booking_created_at", table_name="booking_events")
    op.drop_table("booking_events")
    op.drop_index("ix_bookings_legacy_reference_hash", table_name="bookings")
    op.drop_column("bookings", "legacy_booking_reference_hash")
    # Newly issued 128-bit booking references are intentionally not downgraded.
