# Administrator authentication

## Configuration

Settings come from, in increasing priority: `.env` at the repository root, `backend/.env`, then real environment variables.

| Variable | Required | Notes |
|---|---|---|
| `JWT_SECRET_KEY` | Yes | At least 32 characters, random. Without it sign-in answers 503; there is no fallback key. |
| `BOOKING_REFERENCE_PEPPER` | Yes, for migrations | At least 32 characters. Never change it once bookings exist (see [UPGRADING.md](UPGRADING.md)). |
| `DATABASE_URL` | No | Default `postgresql+psycopg://railprs:change-me-local@localhost:5432/railprs`. |
| `RATE_LIMIT_REDIS_URL` | No | Default `redis://localhost:6379/0`. Redis must be running or sign-in answers 503. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | No | Default 30. |
| `RATE_LIMIT_ADMIN_LOGIN_PER_MINUTE` | No | Default 5 per client address. |
| `ADMIN_BOOTSTRAP_USERNAME` | Bootstrap only | 3-80 characters, stored in lower case. |
| `ADMIN_BOOTSTRAP_PASSWORD` | Bootstrap only | 12-256 characters. If unset in a terminal, you are prompted. |

Password hashing is Argon2id (`pwdlib` recommended settings) and needs no configuration.

**Upgrading a native install:** the root `.env` used to be ignored when the backend ran from `backend/`; it is now read. Exported variables still win, but any you did not export now take effect. Before restarting, make sure `BOOKING_REFERENCE_PEPPER` in `.env` equals the key your existing bookings were created with ([UPGRADING.md](UPGRADING.md)), and remove `db` / `redis` host names.

## Native setup on Windows (PowerShell)

Needs Python 3.12+, Node.js 22, PostgreSQL 16 (`psql` on PATH) and a Redis-compatible server on port 6379 (for example Memurai, or Redis inside WSL).

Check the services, then create the database (once):

```powershell
Test-NetConnection localhost -Port 5432
Test-NetConnection localhost -Port 6379
psql -U postgres -h localhost -c "CREATE ROLE railprs LOGIN PASSWORD 'change-me-local'"
psql -U postgres -h localhost -c "CREATE DATABASE railprs OWNER railprs"
```

If you choose another password, set `DATABASE_URL` in `.env` to match.

Create `.env` with fresh secrets (from the repository root; skip if you already have one):

```powershell
python -m venv .venv
Set-ExecutionPolicy -Scope Process Bypass
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt -c backend\constraints.txt

Copy-Item .env.example .env
$jwt = python -c "import secrets; print(secrets.token_urlsafe(48))"
$pepper = python -c "import secrets; print(secrets.token_urlsafe(48))"
(Get-Content .env) -replace '^JWT_SECRET_KEY=.*', "JWT_SECRET_KEY=$jwt" -replace '^BOOKING_REFERENCE_PEPPER=.*', "BOOKING_REFERENCE_PEPPER=$pepper" | Set-Content .env -Encoding utf8
```

Migrate, seed, bootstrap and start the API:

```powershell
cd backend
alembic upgrade head
python -m app.seed          # optional demo data
$env:ADMIN_BOOTSTRAP_USERNAME = "admin"
python -m app.bootstrap_admin   # prompts for the password, so it stays out of history
Remove-Item Env:ADMIN_BOOTSTRAP_USERNAME
python -m uvicorn app.main:app --port 8000
```

In a second PowerShell window:

```powershell
cd frontend
npm ci
npm run dev -- --port 5173 --strictPort
```

Open http://localhost:5173/admin and sign in. Use `localhost` or `127.0.0.1` on port 5173; other origins must be added to `CORS_ORIGINS`.

### Verify from PowerShell

```powershell
$cred = Get-Credential -UserName admin -Message "RAIL-PRS administrator"
$body = @{ username = $cred.UserName; password = $cred.GetNetworkCredential().Password } | ConvertTo-Json
$login = Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/v1/admin/login -ContentType "application/json" -Body $body
Invoke-RestMethod -Uri http://localhost:8000/api/v1/admin/overview -Headers @{ Authorization = "Bearer $($login.access_token)" }

# Both of these must fail with 401
curl.exe -i http://localhost:8000/api/v1/admin/overview
curl.exe -i -H "Authorization: Bearer RPRS-not-a-token" http://localhost:8000/api/v1/admin/overview
```

## Bootstrap behaviour

- Creates one `ADMIN` account. Once an active `ADMIN` exists it changes nothing and exits successfully.
- Never modifies or resets an existing account. There is no public registration endpoint.
- Lost password: an operator with database access retires the account, then bootstraps a **new username**. The old row is kept because the audit log refers to it.

```sql
UPDATE admin_users SET is_active = false WHERE username = 'admin';
```

## Security notes

- Tokens are HS256 JWTs with `sub`, `role`, `iat`, `exp`, `iss`, `aud`. The role and active flag are re-read from the database on every request.
- The browser keeps the token in `sessionStorage`: it survives refresh, is dropped when the tab closes, and is re-validated with `GET /api/v1/admin/me`. Script injected into the page could read it.
- **Sign out clears the browser only.** The server keeps no token list, so a copied token works until it expires. To revoke everything at once, change `JWT_SECRET_KEY` and restart (first make sure `BOOKING_REFERENCE_PEPPER` is set, or booking references break). To revoke one account, set `is_active = false`.
- There are no passenger accounts. Passengers use booking references, which are never accepted as admin tokens.
- Outside local development, serve both applications over HTTPS. The web server must return `index.html` for `/admin` and `/admin/login`.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| "server is missing a valid JWT_SECRET_KEY" (503) | Set a 32+ character key in `.env` and restart the API. |
| "cannot reach Redis" (503) | Start Redis. A native run must not use the host name `redis`; comment out `RATE_LIMIT_REDIS_URL`. |
| Internal error at sign-in | PostgreSQL unreachable or not migrated. A native run must not use the host name `db`. See the API log. |
| "Invalid username or password" | Wrong credentials. Re-running bootstrap does not change an existing password. |
| "Account is inactive" (403) | The account has `is_active = false`. |
| "Too many requests" (429) | Wait a minute. |
| "The API could not be reached" | API not running, wrong `VITE_API_BASE_URL`, or origin missing from `CORS_ORIGINS`. |
| Signed out after 30 minutes | Expected: tokens are not refreshed. |

## Tests

Use a disposable database; the suite writes to it and refuses to start without one named in the environment. AUTH-15 also creates and drops scratch databases if the role has `CREATEDB`.

```powershell
psql -U postgres -h localhost -c "CREATE DATABASE railprs_test OWNER railprs"
psql -U postgres -h localhost -c "ALTER ROLE railprs CREATEDB"
cd backend
$env:TEST_DATABASE_URL = "postgresql+psycopg://railprs:change-me-local@localhost:5432/railprs_test"
$env:DATABASE_URL = $env:TEST_DATABASE_URL
alembic upgrade head
pytest -q
Remove-Item Env:DATABASE_URL, Env:TEST_DATABASE_URL

cd ..\frontend
npx playwright install chromium
npm run build
npm run test:e2e
```

The full-stack browser tests (`npx playwright test -c playwright.fullstack.config.ts`) write bookings, so run them only against a disposable, seeded database, with `E2E_ADMIN_USERNAME` and `E2E_ADMIN_PASSWORD` set to a bootstrapped account.
