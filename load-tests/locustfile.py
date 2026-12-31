"""Booking lifecycle load test. Use a disposable database (see load-tests/README.md)."""
import os
import random
import uuid
from datetime import datetime, timedelta, timezone

from locust import HttpUser, between, task

IST = timezone(timedelta(hours=5, minutes=30))
HOT_RUN = os.getenv("HOT_RUN") == "1"  # every user books the same train run
TRIP = {"from_code": "HWH", "to_code": "NDLS"}


class Passenger(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        days = 7 if HOT_RUN else random.randint(2, 30)
        self.date = (datetime.now(IST) + timedelta(days=days)).date().isoformat()

    def find_run(self):
        response = self.client.get("/api/v1/trains/search", name="search",
                                   params={**TRIP, "journey_date": self.date})
        rows = response.json() if response.ok else []
        return rows[0]["run_id"] if rows else None

    @task(3)
    def browse(self):
        run_id = self.find_run()
        if run_id:
            self.client.get(f"/api/v1/runs/{run_id}/availability", name="availability",
                            params={**TRIP, "class_code": "SL"})

    @task(1)
    def book_view_cancel(self):
        run_id = self.find_run()
        if not run_id:
            return
        with self.client.post(
            f"/api/v1/runs/{run_id}/bookings", name="book", catch_response=True,
            headers={"Idempotency-Key": str(uuid.uuid4())},
            json={"source_code": "HWH", "destination_code": "NDLS",
                  "passengers": [{"name": "Load Test"}]},
        ) as response:
            if response.status_code != 201:
                response.failure(f"HTTP {response.status_code}")
                return
            booking = response.json()
        auth = {"X-Booking-Reference": booking["booking_reference"]}
        pnr = booking["pnr"]
        self.client.get(f"/api/v1/bookings/{pnr}", headers=auth, name="pnr")
        self.client.get("/api/v1/passenger/bookings", headers=auth, name="history")
        self.client.delete(
            f"/api/v1/bookings/{pnr}/passengers/{booking['passengers'][0]['passenger_id']}",
            headers=auth, name="cancel")
