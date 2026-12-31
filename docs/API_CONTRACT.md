# API Contract — v0.9.6.2

Base URL: `/api/v1`. Health checks are at the root.

## Public and passenger

| Method | Path | Notes |
|---|---|---|
| GET | `/health`, `/health/ready` | Root paths |
| GET | `/trains/search?from_code=&to_code=&journey_date=` | Scheduled, not yet departed runs |
| GET | `/runs/{run_id}/availability?from_code=&to_code=&class_code=` | Advisory |
| POST | `/runs/{run_id}/bookings` | `Idempotency-Key`: random, 32–100 of `A-Z a-z 0-9 _ -` |
| GET | `/bookings/{pnr}` | `X-Booking-Reference` required |
| GET | `/passenger/bookings` | `X-Booking-Reference` required; unknown reference returns `[]` |
| DELETE | `/bookings/{pnr}/passengers/{passenger_id}` | `X-Booking-Reference` required |

## Administration (`Authorization: Bearer <token>`, except login)

| Method | Path |
|---|---|
| POST | `/admin/login` |
| GET | `/admin/me`, `/admin/overview`, `/admin/audit`, `/admin/booking-events` |
| GET, POST | `/admin/stations`, `/admin/trains`, `/admin/runs` |
| GET, PUT | `/admin/trains/{train_id}/stops` |
| GET | `/admin/runs/{run_id}` |
| PATCH | `/admin/runs/{run_id}/status` |
| GET, POST | `/admin/runs/{run_id}/coaches` |
| DELETE | `/admin/coaches/{coach_id}` |
| PUT | `/admin/coaches/{coach_id}/berths` |

## Booking semantics

- 1–6 passengers, allocated in one transaction. Confirmed at once; fare is zero.
- Retry with the same key and payload returns the original booking. On 429, 5xx or a timeout, keep the key.

## Booking responses

Every booking response (create, PNR lookup, history) includes `run_id`.

## Run status (`PATCH /admin/runs/{run_id}/status`, roles ADMIN and OPERATIONS)

Body: `{"run_status": "BOARDING" | "DEPARTED" | "ARRIVED" | "CANCELLED"}`. Transitions other than cancellation return only `run_id` and `run_status`. A cancellation returns:

```json
{"run_id": 123, "run_status": "CANCELLED", "cancelled_now": true, "already_cancelled": false,
 "bookings_cancelled": 4, "passengers_affected": 7, "occupancy_released": 7,
 "cancelled_at": "2026-12-31T10:30:00Z"}
```

- `cancelled_now`: this request performed the cancellation. `already_cancelled`: the run was cancelled before this request. Exactly one is true.
- On a replay (`already_cancelled: true`) the counts and `cancelled_at` describe the **original** operation. Nothing is written: no release, no booking event, no audit row.
- The summary is read from the original `TRANSITION_RUN` audit row. Do not prune those rows.
- Runs cancelled before v0.9.6.2 did not record counts: all three are `null` (unknown, not zero). If an audit row holds only some counts, the others are `null`; the UI then shows none of them. `cancelled_at` then comes from the audit row's creation time, and is `null` if no audit row exists.
- After a lost response or timeout it is safe to send the same request again.

## Availability conflicts (409)

| Code | Extra field | Meaning |
|---|---|---|
| `RUN_NOT_BOOKABLE` | `run_status` | Run not scheduled, or train inactive. The run is cancelled **only** if `run_status` is `CANCELLED` |
| `DEPARTURE_PASSED` | | The train has left the source station |

## Errors

| HTTP | Code | Meaning |
|---|---|---|
| 400 | `INVALID_BOOKING`, `INVALID_JOURNEY_SEGMENT`, `WEAK_IDEMPOTENCY_KEY`, `SAME_STATION` | Invalid request |
| 401 | (admin) | Missing, invalid or expired token; wrong credentials |
| 403 | (admin) | Role not allowed, or inactive account at sign-in |
| 403 | `BOOKING_ACCESS_DENIED` | Wrong reference |
| 404 | `STATION_NOT_FOUND`, `RUN_NOT_FOUND`, `PNR_NOT_FOUND`, `CANCELLATION_NOT_FOUND` | Not found |
| 409 | `REFERENCE_UNAVAILABLE`, `NO_INVENTORY`, `IDEMPOTENCY_KEY_REUSED`, `DEPARTURE_PASSED`, `RUN_NOT_BOOKABLE`, `CANCELLATION_NOT_ALLOWED` | State conflict |
| 429 | `RATE_LIMITED` | Honour `Retry-After` |
| 500 | `INTERNAL_ERROR` | Quote `X-Request-ID` |
| 503 | `RATE_LIMITER_UNAVAILABLE` | Redis unavailable |
| 503 | `AUTH_NOT_CONFIGURED` | `JWT_SECRET_KEY` missing or too short |
