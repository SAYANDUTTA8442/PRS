# System Architecture — RAIL-PRS v0.2

## Architecture decision

Use a modular monolith: one FastAPI deployable with clear modules and one PostgreSQL database. Avoid premature microservices. Redis and Kafka remain future additions after measured need.

## Consistency and berth allocation

PostgreSQL is the authority for reservation ownership. Each physical berth belongs to a dated train run. A journey from route sequence `a` to `b` occupies `[a,b)`. The initial migration adds a GiST exclusion constraint on `run_berth_id` and `segment`; intersecting ranges for the same berth cannot commit.

The service holds a train-run row lock while allocating passengers, then selects one free matching berth with a single `NOT EXISTS` occupancy query and locks that berth row. The exclusion constraint remains the final overlap guard. The exclusion constraint is the final guard. All passengers in one booking are allocated within one transaction; failure for one passenger rolls back the entire booking.

## Idempotency

Each create-booking request requires an `Idempotency-Key`. The database enforces uniqueness and stores a SHA-256 hash of the normalized request. A retry with the same key and same payload returns the original booking. A changed payload with the same key is rejected.

## Transaction boundary and limitations

The current booking endpoint immediately confirms prototype inventory and does not call a payment provider. Production-style payment saga, expiry holds, retry/outbox publication, quota policy, RAC/WL state machine and refund reconciliation are future milestones. Do not keep database transactions open around external network calls.

## Security boundary

Administrator authentication and role-based access are implemented for administrative routes. Passenger accounts and cross-device identity are not implemented; passenger booking access currently uses private booking-reference credentials. The prototype must not be exposed as a production railway reservation service or used with real passenger data.

## Scaling path

Establish a correct PostgreSQL baseline, then measure connection pool behavior, lock waits and response percentiles. Redis may serve advisory search caches; it must never decide berth ownership. Kafka may carry committed outbox events once asynchronous consumers exist.
