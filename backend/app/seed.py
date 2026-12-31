from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from app.core.database import SessionLocal
from app.models.entities import Station, Train, TrainRun, TrainStop, RunStop, RunCoach, RunBerth


INDIA_TZ = ZoneInfo("Asia/Kolkata")
SEED_DAYS = 30


def main():
    db = SessionLocal()
    try:
        station_data = [
            ("HWH", "Howrah Junction", "Kolkata", "West Bengal"),
            ("ASN", "Asansol Junction", "Asansol", "West Bengal"),
            ("DHN", "Dhanbad Junction", "Dhanbad", "Jharkhand"),
            ("GAYA", "Gaya Junction", "Gaya", "Bihar"),
            ("NDLS", "New Delhi", "Delhi", "Delhi"),
        ]
        stations = {}
        for code, name, city, state in station_data:
            obj = db.execute(select(Station).where(Station.station_code == code)).scalar_one_or_none()
            if obj is None:
                obj = Station(station_code=code, station_name=name, city=city, state=state)
                db.add(obj)
                db.flush()
            stations[code] = obj

        train = db.execute(select(Train).where(Train.train_number == "99001")).scalar_one_or_none()
        if train is None:
            train = Train(train_number="99001", train_name="RAIL-PRS Demo Express", train_type="DEMO")
            db.add(train)
            db.flush()

        # A reusable route template is seeded before the dated run so the
        # administrative route editor has a valid starting configuration.
        schedule = [
            ("HWH", None, time(22, 0), 0),
            ("ASN", time(23, 50), time(23, 55), 0),
            ("DHN", time(1, 45), time(1, 50), 1),
            ("GAYA", time(4, 20), time(4, 25), 1),
            ("NDLS", time(10, 30), None, 1),
        ]
        template = db.execute(
            select(TrainStop).where(TrainStop.train_id == train.train_id).order_by(TrainStop.stop_sequence)
        ).scalars().all()
        if not template:
            template = [
                TrainStop(
                    train_id=train.train_id,
                    station_id=stations[code].station_id,
                    stop_sequence=sequence,
                    arrival_time=arrival,
                    departure_time=departure,
                    day_offset=day_offset,
                )
                for sequence, (code, arrival, departure, day_offset) in enumerate(schedule, start=1)
            ]
            db.add_all(template)
            db.flush()

        # Keep a rolling window of demo runs. Re-running the seed tops it up.
        today = datetime.now(INDIA_TZ).date()
        for days_ahead in range(1, SEED_DAYS + 1):
            run_date = today + timedelta(days=days_ahead)
            run = db.execute(select(TrainRun).where(
                TrainRun.train_id == train.train_id, TrainRun.journey_date == run_date
            )).scalar_one_or_none()
            if run is None:
                run = TrainRun(train_id=train.train_id, journey_date=run_date)
                db.add(run)
                db.flush()

            existing_stops = db.execute(
                select(RunStop).where(RunStop.run_id == run.run_id).order_by(RunStop.stop_sequence)
            ).scalars().all()
            if not existing_stops:
                run_stops = []
                for sequence, (code, arrival, departure, day_offset) in enumerate(schedule, start=1):
                    base_date = run_date + timedelta(days=day_offset)
                    run_stops.append(RunStop(
                        run_id=run.run_id,
                        station_id=stations[code].station_id,
                        stop_sequence=sequence,
                        arrival_time=datetime.combine(base_date, arrival).replace(tzinfo=INDIA_TZ) if arrival else None,
                        departure_time=datetime.combine(base_date, departure).replace(tzinfo=INDIA_TZ) if departure else None,
                    ))
                db.add_all(run_stops)
            elif all(stop.arrival_time is None and stop.departure_time is None for stop in existing_stops):
                # Backfill timestamps for databases created by the v0.4 seed script.
                for stop, (code, arrival, departure, day_offset) in zip(existing_stops, schedule):
                    base_date = run_date + timedelta(days=day_offset)
                    stop.station_id = stations[code].station_id
                    stop.arrival_time = datetime.combine(base_date, arrival).replace(tzinfo=INDIA_TZ) if arrival else None
                    stop.departure_time = datetime.combine(base_date, departure).replace(tzinfo=INDIA_TZ) if departure else None

            coach = db.execute(select(RunCoach).where(
                RunCoach.run_id == run.run_id, RunCoach.coach_number == "S1"
            )).scalar_one_or_none()
            if coach is None:
                coach = RunCoach(run_id=run.run_id, coach_number="S1", class_code="SL")
                db.add(coach)
                db.flush()
                berth_types = ["LB", "MB", "UB", "LB", "MB", "UB", "SL", "SU"]
                for number, kind in enumerate(berth_types, start=1):
                    db.add(RunBerth(run_coach_id=coach.run_coach_id, berth_number=number, berth_type=kind))

        db.commit()
        print(f"Seeded RAIL-PRS fictional demo runs for the next {SEED_DAYS} days, through {run_date}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
