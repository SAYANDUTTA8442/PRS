"""Index bookings by run and booking events by time."""
from alembic import op

revision = "0008_query_indexes"
down_revision = "0007_security_audit_monitoring"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_bookings_run_id", "bookings", ["run_id"])
    op.create_index("ix_booking_events_created_at", "booking_events", ["created_at", "event_id"])


def downgrade():
    op.drop_index("ix_booking_events_created_at", table_name="booking_events")
    op.drop_index("ix_bookings_run_id", table_name="bookings")
