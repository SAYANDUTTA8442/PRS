from datetime import date, timedelta
from locust import HttpUser, task, between

class PassengerSearchUser(HttpUser):
    wait_time = between(1, 3)

    @task(5)
    def search_trains(self):
        self.client.get(
            "/api/v1/trains/search",
            params={
                "from_code": "HWH",
                "to_code": "NDLS",
                "journey_date": (date.today() + timedelta(days=7)).isoformat(),
            },
            name="/api/v1/trains/search",
        )

    @task(2)
    def health(self):
        self.client.get("/health", name="/health")
