# PRS v0.9.6.2-final.1: backend test database isolation

## Gaps confirmed before the change
- `.../railprs_test?dbname=railprs` passed the guard and connected to `railprs`.
- On Linux, a lowercase `database_url` environment variable overrode the validated
  `DATABASE_URL`, because settings read names case-insensitively.

## Changed files
| File | Change |
|---|---|
| `backend/tests/database_guard.py` | New. URL validation and the `DATABASE_URL` hand-off. |
| `backend/tests/conftest.py` | Calls the guard instead of the suffix check. |
| `backend/tests/test_database_guard.py` | New. Regression tests. |
| `README.md` | One sentence in "Running the tests" on the accepted URL form. |
| `release-notes/v0.9.6.2-final.1/` | New. This summary and the test outputs. |

No application, migration, frontend, CI or dependency file changed. The app still
reports version 0.9.6.2.

## Rules now enforced
- Scheme is `postgresql` or `postgresql+psycopg`.
- No query string or fragment of any kind, including `?sslmode=require`.
- Percent-decoded database name matches `[A-Za-z0-9_-]+_test`.
- Malformed URLs and out-of-range ports are refused.
- `DATABASE_URL` is never a fallback, and every spelling of it is replaced.
- Error messages quote no part of the URL.

## Regression tests (62 cases)
- Valid PostgreSQL `_test` URLs are accepted, and the driver receives that database name.
- Development, demo, SQLite, other-driver, malformed and missing values are refused.
- `dbname`/`database` overrides, repeated or conflicting parameters and `service` are refused.
- Passwords are absent from messages and tracebacks, also end to end through pytest
  with `--showlocals --full-trace`.
- Validation makes no connection.

## Results
| Run | Result | Output |
|---|---|---|
| Untouched v0.9.6.2-final | 129 passed | `baseline-before-change.txt` |
| Guard tests | 62 passed | `guard-tests.txt` |
| Full suite after change | 191 passed, none skipped | `full-suite.txt` |
| Run with `?dbname=railprs` | refused, exit code 4 | `refusal-example.txt` |

Environment: Linux, Python 3.12.3, PostgreSQL 16, local Redis, pinned `constraints.txt`,
throwaway database `railprs_test`.

## Demo database
Your demo database was not reachable from the environment that ran these tests, so it
was not touched. A stand-in database named `railprs`, holding one marker row, was
created on the throwaway server. The full suite ran with `DATABASE_URL` and
`database_url` pointing at it. The SHA-256 of its `pg_dump` was identical before and after:

    930eb179b998326cd428b527f8588dd1816cc447a2b4549036651d8d63ac3cba

## Not verified
- Windows: not run.
- GitHub Actions: not run.
- Frontend and browser tests: not run (no frontend file changed).

## Limits
The guard checks the database name, not which server it is on. Any database whose name
ends in `_test` is treated as disposable.
