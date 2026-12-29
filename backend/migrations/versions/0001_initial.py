from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.create_table(
        "stations",
        sa.Column("station_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("station_code", sa.String(10), nullable=False, unique=True),
        sa.Column("station_name", sa.String(150), nullable=False),
        sa.Column("city", sa.String(100)), sa.Column("state", sa.String(100)),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "trains",
        sa.Column("train_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("train_number", sa.String(10), nullable=False, unique=True),
        sa.Column("train_name", sa.String(150), nullable=False),
        sa.Column("train_type", sa.String(50)),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "train_runs",
        sa.Column("run_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("train_id", sa.BigInteger(), sa.ForeignKey("trains.train_id"), nullable=False),
        sa.Column("journey_date", sa.Date(), nullable=False),
        sa.Column("run_status", sa.String(20), nullable=False, server_default="SCHEDULED"),
        sa.UniqueConstraint("train_id", "journey_date"),
    )
    op.create_index("ix_train_runs_journey_date", "train_runs", ["journey_date"])
    op.create_table(
        "run_stops",
        sa.Column("run_stop_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("run_id", sa.BigInteger(), sa.ForeignKey("train_runs.run_id"), nullable=False),
        sa.Column("station_id", sa.BigInteger(), sa.ForeignKey("stations.station_id"), nullable=False),
        sa.Column("stop_sequence", sa.Integer(), nullable=False),
        sa.Column("arrival_time", sa.DateTime(timezone=True)),
        sa.Column("departure_time", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("run_id", "stop_sequence"),
    )
    op.create_table(
        "run_coaches",
        sa.Column("run_coach_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("run_id", sa.BigInteger(), sa.ForeignKey("train_runs.run_id"), nullable=False),
        sa.Column("coach_number", sa.String(10), nullable=False),
        sa.Column("class_code", sa.String(10), nullable=False),
        sa.UniqueConstraint("run_id", "coach_number"),
    )
    op.create_table(
        "run_berths",
        sa.Column("run_berth_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("run_coach_id", sa.BigInteger(), sa.ForeignKey("run_coaches.run_coach_id"), nullable=False),
        sa.Column("berth_number", sa.Integer(), nullable=False),
        sa.Column("berth_type", sa.String(20), nullable=False),
        sa.UniqueConstraint("run_coach_id", "berth_number"),
    )
    op.create_table(
        "bookings",
        sa.Column("booking_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("pnr", sa.String(16), nullable=False, unique=True),
        sa.Column("idempotency_key", sa.String(100), nullable=False, unique=True),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("run_id", sa.BigInteger(), sa.ForeignKey("train_runs.run_id"), nullable=False),
        sa.Column("source_station_id", sa.BigInteger(), sa.ForeignKey("stations.station_id"), nullable=False),
        sa.Column("destination_station_id", sa.BigInteger(), sa.ForeignKey("stations.station_id"), nullable=False),
        sa.Column("source_sequence", sa.Integer(), nullable=False),
        sa.Column("destination_sequence", sa.Integer(), nullable=False),
        sa.Column("class_code", sa.String(10), nullable=False),
        sa.Column("booking_status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("total_fare", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.CheckConstraint("source_sequence < destination_sequence"),
    )
    op.create_table(
        "booking_passengers",
        sa.Column("passenger_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("booking_id", sa.BigInteger(), sa.ForeignKey("bookings.booking_id"), nullable=False),
        sa.Column("passenger_name", sa.String(100), nullable=False),
        sa.Column("age", sa.Integer()), sa.Column("gender", sa.String(20)),
        sa.Column("preference", sa.String(20)),
        sa.Column("passenger_status", sa.String(20), nullable=False, server_default="PENDING"),
    )
    op.create_table(
        "reservations",
        sa.Column("reservation_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("passenger_id", sa.BigInteger(), sa.ForeignKey("booking_passengers.passenger_id"), nullable=False, unique=True),
        sa.Column("run_berth_id", sa.BigInteger(), sa.ForeignKey("run_berths.run_berth_id")),
        sa.Column("reservation_status", sa.String(20), nullable=False),
        sa.Column("from_sequence", sa.Integer(), nullable=False),
        sa.Column("to_sequence", sa.Integer(), nullable=False),
        sa.Column("allocated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.CheckConstraint("from_sequence < to_sequence"),
    )
    op.create_table(
        "berth_occupancy",
        sa.Column("occupancy_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("reservation_id", sa.BigInteger(), sa.ForeignKey("reservations.reservation_id"), nullable=False, unique=True),
        sa.Column("run_berth_id", sa.BigInteger(), sa.ForeignKey("run_berths.run_berth_id"), nullable=False),
        sa.Column("segment", postgresql.INT4RANGE(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.CheckConstraint("NOT isempty(segment)"),
        postgresql.ExcludeConstraint(
            ("run_berth_id", "="), ("segment", "&&"),
            using="gist", name="ex_berth_occupancy_no_overlap",
        ),
    )
    op.create_index("ix_bookings_pnr", "bookings", ["pnr"], unique=True)
    op.create_index("ix_booking_passengers_booking", "booking_passengers", ["booking_id"])
    op.create_index("ix_reservations_status", "reservations", ["reservation_status"])


def downgrade():
    op.drop_index("ix_reservations_status", table_name="reservations")
    op.drop_index("ix_booking_passengers_booking", table_name="booking_passengers")
    op.drop_index("ix_bookings_pnr", table_name="bookings")
    for table in ["berth_occupancy", "reservations", "booking_passengers", "bookings",
                  "run_berths", "run_coaches", "run_stops", "train_runs", "trains", "stations"]:
        op.drop_table(table)
