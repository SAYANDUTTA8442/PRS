# Security, audit and monitoring runbook

## 1. Distributed API rate limits

The API uses Redis, not process memory, so the same limits apply across Uvicorn workers and API replicas. Limits are per client peer IP and per endpoint group:

| Endpoint group | Default limit |
|---|---:|
| `POST /api/v1/admin/login` | 5/minute |
| `POST /api/v1/runs/{run_id}/bookings` | 10/minute |
| `GET /api/v1/bookings/{pnr}` and passenger history | 30/minute |
| `DELETE /api/v1/bookings/{pnr}/passengers/{passenger_id}` | 10/minute |

Responses over the limit return HTTP 429 with `Retry-After`, `X-RateLimit-Limit` and `X-RateLimit-Remaining`. If Redis is unavailable, sensitive endpoints return HTTP 503 rather than silently disabling protection. Redis is on the Compose network and is not published to the host by default.

For a deployment behind a reverse proxy, the API limits on the socket peer address. Do not enable trust in arbitrary `X-Forwarded-For` headers. Configure the proxy to apply its own per-client limits and ensure only trusted proxy hosts can reach the API.

Adjust the per-minute settings in `.env` only after observing legitimate traffic. Rate limits are defense-in-depth, not a replacement for authentication, bot controls or edge protections.

## 2. Legacy booking-reference upgrade

Migration `0007_security_audit_monitoring` does the following atomically:

1. Generates a fresh 128-bit random reference for each legacy reference shorter than 40 characters.
2. Stores only a keyed HMAC-SHA-256 verifier of the old reference, using `BOOKING_REFERENCE_PEPPER`.
3. Accepts the old reference, and returns the replacement, until the replacement is first used.
4. Clears the old verifier on that first use. A passenger whose response was lost can therefore retry; a legacy reference whose replacement is never used stays valid.

Before running `alembic upgrade head`, set `BOOKING_REFERENCE_PEPPER` to at least 32 cryptographically random characters (for example, generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"`). A configured `JWT_SECRET_KEY` is accepted as a fallback, but a separate pepper is preferred. Keep the pepper unchanged across all API instances and backups until old references have been upgraded. Changing it early makes remaining legacy recovery verifiers unusable. The raw old reference is not retained in the database.

Migration 0007 is intentionally irreversible: active credentials are now 128-bit and cannot safely be narrowed back to the former database constraint. Roll back by restoring a verified pre-migration backup through a deliberate recovery procedure, not by running `alembic downgrade`.

New booking references contain 128 bits of random entropy. The new credential must be treated like a password: do not post it publicly or include it in support logs.

## 3. Passenger business-event audit

Booking creation and passenger cancellation write `booking_events` in the same transaction as the reservation/inventory change. The table records event type, booking ID, actor category, request ID and minimal non-PII details. It deliberately excludes passenger names, booking references, raw request payloads and authentication secrets.

The read endpoint `GET /api/v1/admin/booking-events` is restricted to ADMIN. Current event types are:

- `BOOKING_CONFIRMED`
- `PASSENGER_CANCELLED`
- `BOOKING_CANCELLED` (when the final confirmed passenger is cancelled, or an ADMIN cancels the train run)

This is an append-only application event history for the current prototype, not a tamper-proof compliance ledger. Restrict database write access and include this table in backups.

## 4. Log retention

Compose configures Docker's `json-file` logging driver with `max-size: 10m` and `max-file: 5` for each service. This bounds each service's local container log files to approximately 50 MB. Docker controls rotation; do not also configure an unbounded application file handler.

For production, forward structured stdout/stderr to a centralized log platform with access controls, encryption, retention policy and alerting. Preserve request IDs when correlating API errors. Application logs use route templates rather than concrete PNRs and do not log passenger payloads or booking credentials.

## 5. Prometheus monitoring

Set `METRICS_TOKEN` to a dedicated random secret of at least 32 characters, then start the optional monitoring profile:

```bash
docker compose --profile monitoring up -d
```

Prometheus is published only on host loopback at `http://127.0.0.1:9090`, scrapes the token-protected `/metrics` endpoint every 15 seconds, and retains metrics for 15 days. The API exports request totals and latency histograms with low-cardinality labels (method, route template and status). It does not label metrics with PNRs, references, IPs or passenger attributes.

If monitoring is not configured, `/metrics` returns 404. An invalid or missing scrape token returns 401. Keep the token out of source control and protect access to the Prometheus UI and its persistent volume.

## 6. Validation

CI verifies migration 0007, PostgreSQL booking/cancellation and legacy-reference upgrade behavior, Redis rate limiting and fail-closed behavior, metrics access control, and Playwright passenger workflow tests in Chromium.

The Playwright suite uses stubbed API responses to keep UI workflows deterministic. PostgreSQL integration tests remain the authority for locking, migration and transaction semantics. Before production use, run browser tests against a staging API and add an external uptime/alerting target.


## Prometheus bearer token

Set `METRICS_TOKEN` (32+ characters) in `.env`. Compose passes it to the API and mounts the same value into Prometheus as the secret `/run/secrets/metrics_token`; no token file needs to be created.

## Active booking references (0.9.4, migration 0009)

Only a keyed verifier is stored. References already issued keep working. `BOOKING_REFERENCE_PEPPER` is required to run the migration and to book, and changing it invalidates every reference. A database backup taken before 0009 still holds plain-text references: protect or delete it.
