
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import declarative_base, sessionmaker

# Project root is the parent of the backend directory.
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

# DATABASE_PATH lets a deployment keep the history file on a mounted volume
# (SCRUM-47) without hiding the tariff data under data/.
_DB_FILE = Path(os.environ["DATABASE_PATH"]) if os.environ.get("DATABASE_PATH") else DATA_DIR / "billwakeel.db"
_DB_FILE.parent.mkdir(parents=True, exist_ok=True)

DATABASE_URL = f"sqlite:///{_DB_FILE.as_posix()}"

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)

Base = declarative_base()


def utcnow() -> datetime:
    """Timestamp default for new rows.

    Naive UTC so it is stored consistently in the SQLite TEXT column and
    sortable; every reader gets the same reference frame.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)


def get_db():
    """Provide a database session and close it after use.

    Used as a FastAPI dependency: ``Depends(get_db)``. Tests override this
    dependency with a generator that yields a session bound to a temporary
    engine, so no test ever touches the real database file.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db(bind: Optional[Engine] = None) -> None:
    """Create tables and apply lightweight SQLite schema updates.

    ``bind`` defaults to the app's engine; tests pass an engine bound to a
    temporary file so the real ``data/billwakeel.db`` is never touched.
    """
    from models import db_models  # noqa: F401 — registers the models on Base

    target = bind or engine
    Base.metadata.create_all(bind=target)

    columns = {
        column["name"]
        for column in inspect(target).get_columns("bills")
    }

    with target.begin() as connection:
        if "warnings" not in columns:
            connection.execute(
                text(
                    "ALTER TABLE bills "
                    "ADD COLUMN warnings JSON NOT NULL DEFAULT '[]'"
                )
            )

        # SCRUM-42: session-scoped bills. Databases created before this
        # migration have neither column; the upgrade is one-time and
        # idempotent. ``session_id`` backfills with "" — a reserved value
        # the frontend never generates, so pre-session bills stay hidden
        # from every user. ``created_at`` backfills existing rows with the
        # upgrade time, which is their only honest "known" time.
        if "session_id" not in columns:
            connection.execute(
                text(
                    "ALTER TABLE bills "
                    "ADD COLUMN session_id VARCHAR(255) NOT NULL DEFAULT ''"
                )
            )
        if "created_at" not in columns:
            connection.execute(
                text(
                    "ALTER TABLE bills ADD COLUMN created_at DATETIME"
                )
            )
            connection.execute(
                text(
                    "UPDATE bills SET created_at = :now WHERE created_at IS NULL"
                ),
                {"now": utcnow()},
            )

        # The model indexes session_id; new databases already have it from
        # the metadata, so only create it on upgraded ones.
        if "session_id" in columns:
            connection.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_bills_session_id "
                    "ON bills (session_id)"
                )
            )
