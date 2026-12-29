"""Add public booking reference to reservation records."""
from alembic import op
import sqlalchemy as sa

revision = "0005_booking_reference"
down_revision = "0004_run_lifecycle_inventory"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("bookings", sa.Column("booking_reference", sa.String(length=20), nullable=True))
    op.execute(
        "UPDATE bookings SET booking_reference = "
        "'RPRS-' || upper(substr(md5(random()::text || clock_timestamp()::text || booking_id::text), 1, 10))"
    )
    op.alter_column("bookings", "booking_reference", nullable=False)
    op.create_unique_constraint("uq_bookings_booking_reference", "bookings", ["booking_reference"])


def downgrade():
    op.drop_constraint("uq_bookings_booking_reference", "bookings", type_="unique")
    op.drop_column("bookings", "booking_reference")
