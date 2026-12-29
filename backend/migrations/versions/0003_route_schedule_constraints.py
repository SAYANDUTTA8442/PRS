from alembic import op
import sqlalchemy as sa

revision = "0003_route_schedule_constraints"
down_revision = "0002_admin_security"
branch_labels = None
depends_on = None


def upgrade():
    # The original schema defined TrainStop in the ORM but did not create
    # train_stops in its initial migration. Create it here before route APIs
    # begin using it.
    op.create_table(
        "train_stops",
        sa.Column("stop_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("train_id", sa.BigInteger(), sa.ForeignKey("trains.train_id"), nullable=False),
        sa.Column("station_id", sa.BigInteger(), sa.ForeignKey("stations.station_id"), nullable=False),
        sa.Column("stop_sequence", sa.Integer(), nullable=False),
        sa.Column("arrival_time", sa.Time()),
        sa.Column("departure_time", sa.Time()),
        sa.Column("day_offset", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("train_id", "stop_sequence"),
        sa.UniqueConstraint("train_id", "station_id"),
        sa.CheckConstraint("stop_sequence >= 1", name="ck_train_stops_sequence_positive"),
        sa.CheckConstraint(
            "day_offset >= 0 AND day_offset <= 7",
            name="ck_train_stops_day_offset_range",
        ),
    )


def downgrade():
    op.drop_table("train_stops")
