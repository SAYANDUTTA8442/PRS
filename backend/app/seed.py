\
from datetime import date
from sqlalchemy import select
from app.core.database import SessionLocal
from app.models.entities import Station, Train, TrainRun, RunStop, RunCoach, RunBerth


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
                db.add(obj); db.flush()
            stations[code] = obj

        train = db.execute(select(Train).where(Train.train_number == "99001")).scalar_one_or_none()
        if train is None:
            train = Train(train_number="99001", train_name="RAIL-PRS Demo Express", train_type="DEMO")
            db.add(train); db.flush()

        run_date = date(2027, 1, 15)
        run = db.execute(select(TrainRun).where(
            TrainRun.train_id == train.train_id, TrainRun.journey_date == run_date
        )).scalar_one_or_none()
        if run is None:
            run = TrainRun(train_id=train.train_id, journey_date=run_date)
            db.add(run); db.flush()

        existing_stops = db.execute(select(RunStop).where(RunStop.run_id == run.run_id)).scalars().all()
        if not existing_stops:
            for seq, code in enumerate(["HWH", "ASN", "DHN", "GAYA", "NDLS"], start=1):
                db.add(RunStop(run_id=run.run_id, station_id=stations[code].station_id, stop_sequence=seq))

        coach = db.execute(select(RunCoach).where(
            RunCoach.run_id == run.run_id, RunCoach.coach_number == "S1"
        )).scalar_one_or_none()
        if coach is None:
            coach = RunCoach(run_id=run.run_id, coach_number="S1", class_code="SL")
            db.add(coach); db.flush()
            berth_types = ["LB", "MB", "UB", "LB", "MB", "UB", "SL", "SU"]
            for number, kind in enumerate(berth_types, start=1):
                db.add(RunBerth(run_coach_id=coach.run_coach_id, berth_number=number, berth_type=kind))
        db.commit()
        print(f"Seeded RAIL-PRS fictional demo train run ID {run.run_id} for {run_date}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
