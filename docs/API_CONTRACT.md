# API Contract — v0.2

Base URL: `/api/v1`

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Service health (root path) |
| GET | `/trains/search?from_code=HWH&to_code=NDLS&journey_date=YYYY-MM-DD` | Search scheduled runs |
| GET | `/runs/{run_id}/availability?from_code=HWH&to_code=NDLS&class_code=SL` | Advisory segment availability |
| POST | `/runs/{run_id}/bookings` | Create passenger booking; requires `Idempotency-Key` header |
| GET | `/bookings/{pnr}` | Retrieve PNR and passenger allocations |
| DELETE | `/bookings/{pnr}/passengers/{passenger_id}` | Cancel one confirmed passenger reservation |

## Booking semantics

- Supports 1–6 passengers per booking in the prototype.
- The booking request uses an idempotency key. Reuse the same key for transport retries of the exact same payload. Reuse with a different payload returns HTTP 409.
- All passenger berth allocations are committed in one PostgreSQL transaction. If any passenger cannot be allocated, the entire booking transaction rolls back.
- Successful allocations are CONFIRMED immediately in this prototype. No payment is collected and fare is currently zero.
- HTTP 409 `NO_INVENTORY` means no eligible berth could be allocated at transaction time. Availability responses are advisory only.
- Passenger cancellation releases the physical occupancy row within the same transaction. RAC/WL promotion and refunds are not yet part of cancellation.

## Error codes

| HTTP | Code | Meaning |
|---|---|---|
| 400 | `INVALID_BOOKING` | Invalid run or route segment |
| 404 | `STATION_NOT_FOUND` | Unknown station code |
| 404 | `PNR_NOT_FOUND` | PNR does not exist |
| 409 | `NO_INVENTORY` | No berth available / inventory race |
| 409 | `IDEMPOTENCY_KEY_REUSED` | Key reused with different payload |
