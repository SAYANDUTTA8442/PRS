import asyncio

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from app.core.config import settings


POOL_SIZE, MAX_OVERFLOW = 10, 20
engine_options = {"pool_pre_ping": True}
if not settings.database_url.startswith("sqlite"):
    engine_options.update({"pool_size": POOL_SIZE, "max_overflow": MAX_OVERFLOW})
else:
    engine_options.update({"connect_args": {"check_same_thread": False}})

engine = create_engine(settings.database_url, **engine_options)
# Health probes use their own short-lived connection, so a saturated request
# pool cannot make readiness wait behind ordinary traffic.
probe_engine = create_engine(settings.database_url, **(
    {} if settings.database_url.startswith("sqlite") else {
        "pool_size": 1, "max_overflow": 1, "pool_timeout": 2, "pool_pre_ping": True,
        "connect_args": {"connect_timeout": 2, "options": "-c statement_timeout=2000"},
    }))
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


# Admit only as many database requests as there are pooled connections. Without
# this, worker threads block waiting for a connection while the requests holding
# connections wait for a worker thread to finish, and everything stalls until the
# pool times out. Waiting here is async, so it occupies no thread.
db_slots = asyncio.Semaphore(POOL_SIZE + MAX_OVERFLOW)


async def get_db():
    async with db_slots:
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()
