# Test Strategy — v0.2

## Implemented automated checks
- FastAPI health response
- OpenAPI contains booking and PNR routes
- Half-open segment overlap semantics
- PNR format and request-hash stability

## Required PostgreSQL integration tests
- Apply migration to empty PostgreSQL 16 database
- Verify exclusion constraint rejects intersecting ranges
- Verify adjacent `[1,4)` and `[4,7)` are allowed
- Verify independent train runs have independent inventory
- Verify all passengers in a booking roll back if one passenger cannot be allocated
- Verify same idempotency key returns the same PNR
- Verify same idempotency key with changed payload returns conflict
- Race multiple API processes for one overlapping berth; only one allocation may commit
- Verify cancellation releases only the cancelled passenger segment

## Load test
Locust includes search-heavy requests. Add realistic booking traffic only after a seeded, isolated test database and repeatable reset procedure exist. Ramp 50, 100, 250, 500 and 1,000 users. Record hardware, requests/sec, p50/p95/p99 latency, errors, CPU, memory, DB connections and lock waits. A user target is not proof of capacity.

## v0.9.6.2 cancellation lifecycle

| Area | Where | Level |
|---|---|---|
| Replay summary, roles, legacy audit rows, contracts | `backend/tests/test_cancellation_lifecycle.py` | PostgreSQL |
| Booking / admin / passenger cancellation races (both orders) | same | PostgreSQL row locks |
| Rollback after all writes are flushed | same | PostgreSQL |
| Cancelled-run UI, stale responses, dialog, retry | `frontend/e2e/cancellation-lifecycle.spec.ts` | Browser, stubbed API |
| Coach layout isolation and drafts | `frontend/e2e/coach-layout.spec.ts` | Browser, stubbed API |
| Book, cancel run, replay, passenger view | `frontend/e2e-full/cancellation.spec.ts` | Browser, full stack |

| Missing or partial audit summary | both cancellation specs/tests | PostgreSQL and browser |
| Full-stack database guard | `frontend/e2e-full/testDatabase.ts` | Checked manually |
