# Database Design — v0.2

Core tables: stations, trains, train_runs, run_stops, run_coaches, run_berths, bookings, booking_passengers, reservations and berth_occupancy.

## Segment convention

A passenger travelling from route stop sequence `a` to `b` occupies half-open interval `[a,b)`. This allows adjacent non-overlapping trips to share a physical berth.

## Critical constraint

`EXCLUDE USING gist (run_berth_id WITH =, segment WITH &&)` prevents intersecting occupancy ranges on one physical berth. `btree_gist` is installed by migration to support equality on the berth key alongside range overlap.

## Booking integrity

- `bookings.idempotency_key` is unique.
- `bookings.request_hash` prevents a key from being reused for a different payload.
- One reservation per passenger is enforced by a unique FK.
- Confirmed berth allocations create one row in `berth_occupancy`.
- Cancellation removes the active occupancy row and retains the reservation row as history.

## Deferred schema work

Quota inventory, RAC/WL queue history, payment orders/transactions/refunds, chart snapshots, audit events and transactional outbox are future migrations requiring state-transition invariants.
