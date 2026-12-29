"""Create the first administrator from environment variables.

Run once after migrations:
  ADMIN_BOOTSTRAP_USERNAME=admin ADMIN_BOOTSTRAP_PASSWORD='...' python -m app.bootstrap_admin
"""
import os
import sys

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.entities import AdminUser
from app.security import hash_password


def main():
    username = os.getenv("ADMIN_BOOTSTRAP_USERNAME", "").strip().lower()
    password = os.getenv("ADMIN_BOOTSTRAP_PASSWORD", "")
    if not username or not password:
        raise SystemExit("Set ADMIN_BOOTSTRAP_USERNAME and ADMIN_BOOTSTRAP_PASSWORD.")
    if len(password) < 12:
        raise SystemExit("Bootstrap password must contain at least 12 characters.")

    db = SessionLocal()
    try:
        existing = db.execute(select(AdminUser).where(AdminUser.username == username)).scalar_one_or_none()
        if existing:
            raise SystemExit("Administrator already exists; bootstrap never overwrites accounts.")
        db.add(AdminUser(username=username, password_hash=hash_password(password), role="ADMIN"))
        db.commit()
        print(f"Created initial administrator '{username}'.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
