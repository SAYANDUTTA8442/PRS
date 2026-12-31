# Load test

Use a disposable, migrated and seeded database. All simulated users share one IP, so raise the limits for this run only:

    export RATE_LIMIT_BOOKING_PER_MINUTE=1000000 RATE_LIMIT_PNR_PER_MINUTE=1000000 RATE_LIMIT_CANCELLATION_PER_MINUTE=1000000
    psql "postgresql://USER:PASSWORD@localhost:5432/DB" -f load-tests/prepare.sql
    pip install locust
    locust -f load-tests/locustfile.py --host http://localhost:8000 --headless -u 200 -r 20 -t 2m

Add `HOT_RUN=1` to send every user to one train run.
