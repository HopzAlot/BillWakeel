# tests/conftest.py
# Lets tests import backend modules (main, config, models, api) the same way
# the app does when it runs from the backend/ folder.
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND = str(REPO_ROOT / "backend")
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from db import get_db, init_db


@pytest.fixture(autouse=True)
def db_override():
    """Point the app's ``get_db`` dependency at a fresh in-memory database.

    Every endpoint that takes ``db: Session = Depends(get_db)`` is
    intercepted, so no API test ever touches the real ``data/billwakeel.db``
    (Brief B6: "Do not commit data/billwakeel.db"). A StaticPool keeps all
    sessions on one connection, so the schema created by ``init_db`` and the
    sessions handed to the endpoints share it.

    Pure unit tests that build their own engines are unaffected: they never
    go through the app's dependency.
    """
    from main import app

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    init_db(bind=engine)
    TestSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def _override():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override
    yield
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.fixture(autouse=True)
def isolated_upload_dir(tmp_path_factory, monkeypatch):
    """Uploads go to a per-test temp folder, never to data/uploads (SCRUM-48).

    Before this, every test that uploaded a file left a 104-byte fake in the
    real upload folder. An absolute path replaces the repo-relative default.
    """
    from config import settings

    folder = tmp_path_factory.mktemp("uploads")
    monkeypatch.setattr(settings, "upload_dir", str(folder))
    monkeypatch.setattr(settings, "keep_uploads", False)
    return folder


@pytest.fixture(autouse=True)
def fresh_usage_guard():
    """The reading cache and per-session counters are process memory; start
    every test with them empty so tests cannot affect each other (SCRUM-47)."""
    from services import gemini, usage_guard

    usage_guard.reset_all()
    gemini._day_count.update(day=None, calls=0)
    yield
    usage_guard.reset_all()
