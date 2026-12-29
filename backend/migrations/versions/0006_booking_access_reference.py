"""Expand booking reference into a high-entropy passenger access credential."""
from alembic import op
import sqlalchemy as sa

revision = "0006_booking_access_reference"
down_revision = "0005_booking_reference"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column("bookings", "booking_reference", existing_type=sa.String(length=20), type_=sa.String(length=40), existing_nullable=False)


def downgrade():
    op.alter_column("bookings", "booking_reference", existing_type=sa.String(length=40), type_=sa.String(length=20), existing_nullable=False)
