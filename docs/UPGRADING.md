# Upgrading an existing database past migration 0009

Migration 0009 is irreversible and drops a column the old application needs.

1. **Find the current effective key.** It is `BOOKING_REFERENCE_PEPPER` if that was set, otherwise `JWT_SECRET_KEY`.
2. **Set `BOOKING_REFERENCE_PEPPER` to exactly that value.** Do not generate a new one: old legacy references would stop working, and nothing can detect this during migration. Only a new installation, with no bookings, should use a fresh random value.
3. **Stop all old API instances.**
4. **Back up** (`bash scripts/backup.sh`). The backup holds plain-text references: encrypt or restrict it, and delete it when no longer needed.
5. `alembic upgrade head`
6. Deploy the new API and frontend together.
7. Check that a reference issued before the upgrade still opens its booking, then reopen traffic.

To roll back, restore the backup and the old application.

## Browser storage

Booking references stay in `localStorage` until removed with "Forget saved references". An unresolved booking, including passenger details, stays until it is resolved or deliberately discarded; it does not expire. Once the booking is known to exist, passenger details are removed and only the PNR and idempotency key remain. Booking is blocked when this record cannot be saved. Script injection or a shared browser profile can read it.
