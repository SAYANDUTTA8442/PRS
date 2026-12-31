"""Store only keyed verifiers for active booking references. Irreversible."""
from alembic import op
import sqlalchemy as sa

from app.security import booking_reference_digest, legacy_booking_reference_digest

revision = "0009_hash_booking_references"
down_revision = "0008_query_indexes"
branch_labels = None
depends_on = None


def upgrade():
    legacy_booking_reference_digest("pepper-check")  # fail early if unset
    op.add_column("bookings", sa.Column("booking_reference_hash", sa.String(64)))
    connection = op.get_bind()
    rows = connection.execute(sa.text("SELECT booking_id, booking_reference FROM bookings")).all()
    for booking_id, reference in rows:
        connection.execute(
            sa.text("UPDATE bookings SET booking_reference_hash = :h WHERE booking_id = :i"),
            {"h": booking_reference_digest(reference), "i": booking_id},
        )
    op.alter_column("bookings", "booking_reference_hash", nullable=False)
    op.create_unique_constraint("uq_bookings_reference_hash", "bookings", ["booking_reference_hash"])
    op.drop_column("bookings", "booking_reference")


def downgrade():
    raise RuntimeError("Booking references cannot be recovered from their verifiers.")
