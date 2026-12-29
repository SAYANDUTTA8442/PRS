from alembic import op
import sqlalchemy as sa

revision = "0004_run_lifecycle_inventory"
down_revision = "0003_route_schedule_constraints"
branch_labels = None
depends_on = None


def upgrade():
    op.create_check_constraint(
        "ck_train_runs_status", "train_runs",
        "run_status IN ('SCHEDULED', 'BOARDING', 'DEPARTED', 'ARRIVED', 'CANCELLED')",
    )
    op.create_check_constraint(
        "ck_run_coaches_number_nonblank", "run_coaches",
        "length(trim(coach_number)) > 0",
    )
    op.create_check_constraint(
        "ck_run_coaches_class_nonblank", "run_coaches",
        "length(trim(class_code)) > 0",
    )
    op.create_check_constraint(
        "ck_run_berths_number_positive", "run_berths", "berth_number >= 1",
    )
    op.create_check_constraint(
        "ck_run_berths_type_allowed", "run_berths",
        "berth_type IN ('LB', 'MB', 'UB', 'SL', 'SU', 'SIDE_L', 'SIDE_U', 'SEAT')",
    )
    op.create_index("ix_run_coaches_run_id", "run_coaches", ["run_id"])
    op.create_index("ix_run_berths_run_coach_id", "run_berths", ["run_coach_id"])


def downgrade():
    op.drop_index("ix_run_berths_run_coach_id", table_name="run_berths")
    op.drop_index("ix_run_coaches_run_id", table_name="run_coaches")
    op.drop_constraint("ck_run_berths_type_allowed", "run_berths", type_="check")
    op.drop_constraint("ck_run_berths_number_positive", "run_berths", type_="check")
    op.drop_constraint("ck_run_coaches_class_nonblank", "run_coaches", type_="check")
    op.drop_constraint("ck_run_coaches_number_nonblank", "run_coaches", type_="check")
    op.drop_constraint("ck_train_runs_status", "train_runs", type_="check")
