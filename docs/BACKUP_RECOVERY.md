# PostgreSQL Backup and Recovery Runbook

RAIL-PRS stores booking, passenger and berth-allocation state in PostgreSQL. A database backup contains sensitive passenger and booking data; treat it as confidential production data even when used for this academic prototype.

## Create a backup

Start the Compose stack and ensure the database is healthy. From the repository root run:

```bash
bash scripts/backup.sh
```

The script writes a PostgreSQL custom-format archive under `backups/`, validates that PostgreSQL can read the archive directory, computes a SHA-256 checksum, and restricts local file permissions. Set `BACKUP_DIR` to a mounted encrypted volume when appropriate:

```bash
BACKUP_DIR=/secure/rail-prs-backups bash scripts/backup.sh
```

The archive and its `.sha256` file are deliberately ignored by Git. Do not email or commit raw backups. Copy backups to an access-controlled, encrypted off-host location and protect the encryption keys separately.

## Verify that a backup can be restored

Run:

```bash
bash scripts/verify_backup.sh backups/rail-prs-YYYYMMDDTHHMMSSZ.dump
```

The verification script:
1. verifies the SHA-256 checksum;
2. creates a uniquely named temporary database in the Compose PostgreSQL service;
3. restores the archive with `pg_restore --exit-on-error`;
4. checks that Alembic migration metadata and the booking, reservation and berth-occupancy tables exist; and
5. drops the temporary database on success or failure.

This is a restore test, not a restore into the live database. It does not overwrite or modify the configured application database.

## Recovery procedure

For a deliberate recovery, first stop the API and any workers that can write to the target database. Preserve a backup of the current target before changing it. Restore into a newly created, empty staging/recovery database owned by the configured PostgreSQL application role. Confirm `alembic current`, inspect the expected migration revision and row counts, and run read-only application smoke checks against that restored copy before changing the application connection. Do not run the repository's mutating integration-test suite against recovered passenger data.

Do not restore directly over a live database. Validate the target database name and backup file with a second operator/reviewer before any destructive operation. A successful scratch-database verification is required before a backup is considered recoverable.

## Operational policy

- Define a backup cadence and retention period appropriate to the environment; this repository does not schedule backups automatically.
- Keep at least one encrypted copy outside the machine/volume hosting PostgreSQL.
- Restrict backup directory and object-store access to authorised operators.
- Record backup time, checksum, storage location and verification result without recording secrets.
- Perform and record periodic restore drills. A file existing on disk is not proof of recoverability.
- Backups do not include `.env`, JWT signing keys, TLS private keys or external secrets. Back up configuration and secrets through a separate encrypted secrets-management process.
