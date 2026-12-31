from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, BrokenBarrierError

from sqlalchemy import (
    create_engine,
    text,
)
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.slow_reads import watch

settings = get_settings()

POOL_SIZE = 15
WARM = 6

engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    # The same limit as before (5 kept + 10 more): but all of them are kept. A search reads up to ten places at once, and each connection
    # above five was opened again on every turn (about half a second each on SQL Server).
    pool_size=POOL_SIZE,
    max_overflow=0,
    future=True,
)

watch(engine)          # a slow statement says why it was slow (app/db/slow_reads.py)

SessionLocal = sessionmaker(
    bind=engine,
    class_=Session,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)

def warm_db_pool() -> None:
    """
    Open and validate the first database connections
    during application startup, side by side.

    This moves the first SQL Server connection
    cost out of the first patient request.
    """

    ready = Barrier(WARM)

    def one(_number: int) -> None:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1")).scalar_one()
            try:
                ready.wait(timeout=5)          # held together, so that each of them is another connection
            except BrokenBarrierError:
                pass

    with ThreadPoolExecutor(max_workers=WARM) as workers:
        list(workers.map(one, range(WARM)))

def get_db_session() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
