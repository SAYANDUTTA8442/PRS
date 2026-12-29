from alembic import op
import sqlalchemy as sa

revision = "0003_route_schedule_constraints"
down_revision = "0002_admin_security"
branch_labels = None
depends_on = None


def upgrade():
    op.create_check_constraint(
        "ck_train_stops_sequence_positive",
        "train_stops",
        "stop_sequence >= 1",
    )
    op.create_check_constraint(
        "ck_train_stops_day_offset_range",
        "train_stops",
        "day_offset >= 0 AND day_offset <= 7",
    )


def downgrade():
    op.drop_constraint("ck_train_stops_day_offset_range", "train_stops", type_="check")
    op.drop_constraint("ck_train_stops_sequence_positive", "train_stops", type_="check")
