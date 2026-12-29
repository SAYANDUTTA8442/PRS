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

## Reliability and operations upgrade

- Passenger-facing API errors distinguish connectivity failures, timeouts, authentication, validation, conflicts and rate limits.
- Uncertain booking submissions are retained in session storage and retried with the same idempotency key, reducing duplicate-booking risk after a lost response.
- Booking references are persisted defensively; the ticket warns passengers when browser storage is unavailable.
- HTTP request logs are JSON structured, include a correlatable request ID, route template, status and duration, and intentionally omit raw paths, query strings and request bodies.
- PostgreSQL custom-format backups include a SHA-256 checksum; a scratch-database restore verifier and CI restore smoke test check recoverability.

See [the backup and recovery runbook](docs/BACKUP_RECOVERY.md). Backups contain confidential booking data and must be stored encrypted and off-host.

## Implemented in v0.9.1

- Printable electronic ticket with browser PDF export via the print dialog
- Passenger dashboard with upcoming, previous and cancelled journey separation using the Asia/Kolkata calendar date
- Dashboard aggregates journeys across saved booking references, tolerates individual stale references and refreshes the full aggregate after cancellation
- Private booking-reference credential (128-bit random token) for passenger history and cancellation
- Passenger-initiated cancellation requires the booking reference; berth occupancy is deleted in the same database transaction and availability is immediately released
- Ticket details include scheduled departure from the source station and arrival at the destination station, displayed in IST
- Dashboard stores references locally in the browser; users should retain the ticket/reference for recovery on another device

## Implemented in v0.8

- Passenger booking captures name, age, gender, selected class and optional berth preference
- Berth preference is a best-effort allocation priority, with fallback to any available berth in the selected class
- Unique PNR and independent booking reference generated for each booking
- Ticket response includes train, date, source/destination, class, fare and passenger/berth details
- Booking lifecycle reports CONFIRMED, PARTIALLY_CANCELLED and CANCELLED states supported by the current model
- RAC and waitlist are not advertised: queueing, promotion and charting are not implemented

## Implemented in v0.7

- Passenger train search by active source station, destination station and journey date, restricted to scheduled runs with correct route direction
- Search results include scheduled departure and arrival timestamps
- Segment-aware, coach-wise berth availability for every coach and travel class
- Availability counts exclude berths occupied by overlapping journey segments; adjacent segments may reuse the same berth
- Passenger UI displays per-coach inventory and lets the passenger select a class before the existing prototype booking flow

## Implemented in v0.6

- Controlled train-run lifecycle: SCHEDULED → BOARDING → DEPARTED → ARRIVED, with cancellation before departure
- Run cancellation atomically cancels bookings and passenger reservations and releases berth occupancy
- Coach creation, class assignment and coach removal before booking
- Generated/replaced berth layouts with sequential berth numbering and supported berth-type validation
- Inventory mutation blocked after bookings exist or the run leaves SCHEDULED
- Database constraints for lifecycle values and valid berth numbers/types
- Run-row locking serializes booking creation against lifecycle transitions

## Implemented in v0.5

- Ordered train route templates with station, arrival/departure time and day-offset validation
- Route replacement protected by role-based access and audit logging
- Route templates become immutable after the first dated run, preventing changes from silently rewriting operational schedules
- Dated train-run creation from a route template, using Asia/Kolkata timestamps
- Each train run receives an independent stop-time snapshot
- Admin APIs to list and inspect scheduled runs
- PostgreSQL constraints for positive stop sequence and bounded day offsets
- Admin workspace screens for route editing and run scheduling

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

Actual payment processing, fare calculation, quota policy, RAC/WL creation and promotion, chart preparation workflow, outbox/event publishing, and a measured 1,000-user benchmark. The initial booking API confirms a prototype reservation without charging payment; do not use it for real ticketing.

## Quick start

Requirements: Docker Desktop (or Docker Engine + Compose), Git.

```bash
cp .env.example .env
docker compose up --build -d
docker compose exec api alembic upgrade head
docker compose exec api python -m app.seed
# Set a strong password; the command does not create an account if one already exists.
docker compose exec -e ADMIN_BOOTSTRAP_USERNAME=admin -e ADMIN_BOOTSTRAP_PASSWORD='replace-with-a-strong-password' api python -m app.bootstrap_admin
```

Set a unique, cryptographically random `JWT_SECRET_KEY` in `.env` before starting the API. The demo seed creates a sample route and a dated run; that sample route is intentionally locked. Use **Add train** in the admin workspace to create a train whose route you can configure.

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

## Administration API

The first administrator is created only through `python -m app.bootstrap_admin`; there is no public signup route. Set `JWT_SECRET_KEY` to a cryptographically random secret (minimum 32 characters) before starting the API. Login at `POST /api/v1/admin/login`; send the returned bearer token to protected routes. Access tokens expire after 30 minutes by default. `ADMIN` and `OPERATIONS` can edit routes and schedule runs; `VIEWER` has read-only access.

### Route and schedule workflow

1. Create stations and a train using the admin master-data endpoints.
2. Set the ordered route with `PUT /api/v1/admin/trains/{train_id}/stops`. The first stop needs a departure time, the final stop needs an arrival time, and all events must be chronological. `day_offset` is relative to the journey date in India Standard Time.
3. Schedule a dated run with `POST /api/v1/admin/runs` and JSON body `{"train_id": 1, "journey_date": "2027-01-15"}`.
4. Inspect runs with `GET /api/v1/admin/runs` or `GET /api/v1/admin/runs/{run_id}`.

Route templates are frozen once the first run is created for that train. Existing and future runs therefore retain their own stop snapshots even if route versioning is added later.

## API examples

Search:

```http
GET /api/v1/trains/search?from_code=HWH&to_code=NDLS&journey_date=2027-01-15
```

Availability:

```http
GET /api/v1/runs/1/availability?from_code=HWH&to_code=NDLS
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
  "passengers": [{"name": "Demo Passenger", "age": 24, "gender": "UNDISCLOSED", "preference": "LB"}]
}
```

Lookup:

```http
GET /api/v1/bookings/{PNR}
```

A successful booking response contains a unique numeric PNR, a separate `RPRS-...` booking reference, ticket itinerary details, class, fare, passenger details, allocation status and coach/berth assignment. Berth preferences are best-effort: the allocator tries the requested berth type first and falls back to another free berth in the selected class. This prototype supports confirmed and cancelled reservations (including partially cancelled multi-passenger bookings); RAC and waitlist queues/promotions are not implemented.

Passenger history (send the private booking reference in the header):

```http
GET /api/v1/passenger/bookings
X-Booking-Reference: RPRS-<private-reference>
```

Cancel one passenger (same credential required):

```http
DELETE /api/v1/bookings/{PNR}/passengers/{passenger_id}
X-Booking-Reference: RPRS-<private-reference>
```

Print the displayed ticket and choose **Save as PDF** in the browser print dialog. This is a browser-generated PDF, not a digitally signed or government-issued ticket.

## Consistency model

PostgreSQL is the source of truth for berth ownership. A journey from route sequence `a` to `b` occupies the half-open range `[a,b)`. Adjacent ranges `[1,4)` and `[4,7)` do not overlap. A GiST exclusion constraint on `(run_berth_id, segment)` rejects overlapping occupancy. The application locks candidate berth rows and re-checks occupancy inside its transaction; the database constraint is the final integrity guard.

Availability results are advisory. A berth can be taken after an availability response and before booking. The booking transaction revalidates inventory. The availability endpoint returns a coach-wise breakdown across all classes by default; pass `class_code=SL` to filter to one class. Each coach reports total and currently available berths for the requested journey segment.

## Test and performance caveats

The test scaffold includes unit/API contract tests. Full migration execution and database integration/concurrency tests require PostgreSQL. The 1,000-user value is a target configuration, not a performance claim. Benchmark reports must include hardware, user ramp-up, response percentiles, throughput, errors, and database saturation.


### Run lifecycle and inventory workflow

- Transition a run with `PATCH /api/v1/admin/runs/{run_id}/status`, using `{"run_status":"BOARDING"}`, then `DEPARTED` and `ARRIVED`. A run may be cancelled from `SCHEDULED` or `BOARDING`; no transition is allowed after `ARRIVED` or `CANCELLED`.
- Cancellation updates the run's bookings, passenger reservations and berth occupancy in one transaction. Confirmed PNRs become cancelled and their berths are released.
- Add a coach with `POST /api/v1/admin/runs/{run_id}/coaches`, e.g. `{"coach_number":"S1","class_code":"SL"}`.
- Generate its layout with `PUT /api/v1/admin/coaches/{coach_id}/berths`, e.g. `{"berth_types":["LB","MB","UB","SL","SU"]}`. Berth numbers are assigned sequentially starting at 1.
- Supported berth types: `LB`, `MB`, `UB`, `SL`, `SU`, `SIDE_L`, `SIDE_U`, and `SEAT`.
- Coaches and layouts can be removed/replaced only while the run is `SCHEDULED` and before any booking exists for that run. This prototype deliberately blocks post-booking inventory changes instead of attempting a potentially unsafe reallocation.


## v0.9.3 — Security, audit and operational hardening

- Redis-backed per-IP rate limits protect administrator login, booking creation, PNR/history retrieval and passenger cancellation. Protected requests fail closed with HTTP 503 when Redis is unavailable.
- Migration `0007_security_audit_monitoring` replaces legacy 40-bit booking references with fresh 128-bit credentials. The previous reference is retained only as a keyed, one-time recovery verifier; the first successful use returns the replacement and consumes the old verifier.
- Passenger business events (`BOOKING_CONFIRMED`, `PASSENGER_CANCELLED`, `BOOKING_CANCELLED`) are stored transactionally in `booking_events`. The ADMIN-only `GET /api/v1/admin/booking-events` endpoint exposes operational history without passenger names or access credentials.
- Playwright Chromium tests exercise passenger search, availability, booking, ticket retrieval, passenger history and cancellation in a real browser. These browser tests stub the API; PostgreSQL integration tests continue to validate database transactions and inventory invariants.
- JSON logs are bounded by Docker's `json-file` rotation (10 MB × 5 files per service). Optional Prometheus monitoring is available through the Compose `monitoring` profile; metrics use a dedicated bearer token and 15-day TSDB retention.

Before applying migration 0007, configure a stable random `BOOKING_REFERENCE_PEPPER` of at least 32 characters. It may fall back to `JWT_SECRET_KEY` if that key is set and sufficiently long, but a dedicated pepper is recommended. Do not rotate it until every legacy reference has been upgraded. See [Security, audit and monitoring](docs/SECURITY_OBSERVABILITY.md).
