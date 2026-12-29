# RAIL-PRS — Passenger Reservation System Prototype

Academic prototype for a railway passenger reservation system.

## Project baseline

- Backend: Python 3.12+, FastAPI, SQLAlchemy 2.x
- Database: PostgreSQL 16
- Frontend: React + TypeScript + Vite
- Local deployment: Docker Compose
- Load-test target: 1,000 simulated users (target only; not yet benchmarked)
- Architecture: modular monolith

**Independent academic project:** This repository is not affiliated with, connected to, or authorized by Indian Railways, CRIS or IRCTC. Railway policies, quotas, fares, charting rules and operational integrations are simplified and must be validated before any real-world use.

## Implemented in v0.4

- Argon2 password hashing and short-lived signed JWT access tokens
- Role-based authorization for ADMIN, OPERATIONS and VIEWER roles
- Environment-driven first-admin bootstrap; no public registration endpoint
- Protected operational overview and station/train master-data read/create APIs
- Administrative audit trail for master-data creation
- Frontend administrator sign-in and live database-backed overview

## Implemented in v0.3

- PostgreSQL-backed CI service with migration execution on every push and pull request
- Real PostgreSQL integration tests for overlapping allocation races, adjacent journey segments, idempotent retries and transaction rollback
- Database readiness probe at `GET /health/ready`

## Implemented in v0.2

- PostgreSQL schema and Alembic initial migration
- Station/train/run/coach/berth model
- Train search by station pair and journey date
- Segment-aware availability enquiry
- Booking API for up to six passengers
- PNR generation and PNR lookup
- Transactional berth allocation with row locks
- PostgreSQL GiST exclusion constraint against overlapping berth occupancy
- Idempotency-key protection, including payload mismatch detection
- Passenger-level cancellation and berth release
- React passenger search/booking screen and admin shell
- Pytest scaffold and Locust search workload

## Not yet implemented

Actual payment processing, fare calculation, quota policy, RAC/WL creation and promotion, chart preparation workflow, train-run scheduling CRUD, coach/berth inventory administration, outbox/event publishing, and a measured 1,000-user benchmark. The initial booking API confirms a prototype reservation without charging payment; do not use it for real ticketing.

## Quick start

Requirements: Docker Desktop (or Docker Engine + Compose), Git.

```bash
cp .env.example .env
docker compose up --build -d
docker compose exec api alembic upgrade head
docker compose exec api python -m app.seed
```

Open:
- Passenger/Admin UI: http://localhost:5173
- API: http://localhost:8000
- Swagger: http://localhost:8000/docs

Run tests:

```bash
docker compose exec api pytest -q
```

Run Locust (inside a Python environment with Locust installed):

```bash
locust -f load-tests/locustfile.py --host http://localhost:8000
```

## Administration API (v0.4)\n\nThe first administrator is created only through `python -m app.bootstrap_admin`; there is no public signup route. Set `JWT_SECRET_KEY` to a cryptographically random secret (minimum 32 characters) before starting the API. Login at `POST /api/v1/admin/login`; send the returned bearer token to protected routes. Access tokens expire after 30 minutes by default. `ADMIN` can read audit logs and manage master data; `OPERATIONS` can read and create station/train records; `VIEWER` has read-only access.\n\n## API examples

Search:

```http
GET /api/v1/trains/search?from_code=HWH&to_code=NDLS&journey_date=2027-01-15
```

Availability:

```http
GET /api/v1/runs/1/availability?from_code=HWH&to_code=NDLS&class_code=SL
```

Book (send a fresh UUID in `Idempotency-Key`, and reuse that key only for retries of the same payload):

```http
POST /api/v1/runs/1/bookings
Idempotency-Key: 4c7b9f32-a2c6-45d0-9d45-41ed1f02d441
Content-Type: application/json

{
  "source_code": "HWH",
  "destination_code": "NDLS",
  "class_code": "SL",
  "passengers": [{"name": "Demo Passenger", "age": 24}]
}
```

Lookup:

```http
GET /api/v1/bookings/{PNR}
```

Cancel one passenger:

```http
DELETE /api/v1/bookings/{PNR}/passengers/{passenger_id}
```

## Consistency model

PostgreSQL is the source of truth for berth ownership. A journey from route sequence `a` to `b` occupies the half-open range `[a,b)`. Adjacent ranges `[1,4)` and `[4,7)` do not overlap. A GiST exclusion constraint on `(run_berth_id, segment)` rejects overlapping occupancy. The application locks candidate berth rows and re-checks occupancy inside its transaction; the database constraint is the final integrity guard.

Availability results are advisory. A berth can be taken after an availability response and before booking. The booking transaction revalidates inventory.

## Test and performance caveats

The test scaffold includes unit/API contract tests. Full migration execution and database integration/concurrency tests require PostgreSQL. The 1,000-user value is a target configuration, not a performance claim. Benchmark reports must include hardware, user ramp-up, response percentiles, throughput, errors, and database saturation.
