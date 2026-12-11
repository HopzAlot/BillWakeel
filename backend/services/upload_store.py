"""Where uploaded bill images live, and getting rid of them (SCRUM-48).

Privacy rule: the image is only needed to read the bill once. After a
successful read it is deleted, and an image that was never read is deleted
after a short time. Setting ``KEEP_UPLOADS=1`` keeps images (for developers
and the evaluation runs); the default keeps nothing.

Every delete is checked to be inside the upload folder, so a bad ``file_path``
in the database can never delete anything else.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

from sqlalchemy.orm import Session

from config import settings
from crud.bills import clear_file_path

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def upload_dir() -> Path:
    """The upload folder (relative settings are taken from the repo root)."""
    path = _REPO_ROOT / settings.upload_dir
    path.mkdir(parents=True, exist_ok=True)
    return path


def _inside_upload_dir(path: Path) -> bool:
    try:
        path.resolve().relative_to(upload_dir().resolve())
    except ValueError:
        return False
    return True


def delete_upload_file(file_path: str) -> bool:
    """Delete one stored image. True if a file was removed.

    An empty path (already deleted), a missing file, or a path outside the
    upload folder removes nothing.
    """
    if not file_path:
        return False
    path = Path(file_path)
    if not _inside_upload_dir(path):
        logger.warning("refusing to delete a file outside the upload folder")
        return False
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    except OSError:
        logger.exception("could not delete an uploaded image")
        return False
    return True


def purge_stale_uploads(max_age_seconds: float | None = None) -> int:
    """Delete images older than the retention time (default
    ``settings.upload_retention_minutes``). Returns how many were removed.
    Does nothing when ``KEEP_UPLOADS`` is on."""
    if settings.keep_uploads:
        return 0
    if max_age_seconds is None:
        max_age_seconds = settings.upload_retention_minutes * 60
    cutoff = time.time() - max_age_seconds
    removed = 0
    for path in upload_dir().iterdir():
        if not path.is_file() or path.name.startswith("."):
            continue
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        except OSError:
            logger.exception("could not purge an uploaded image")
    return removed


def discard_image(db: Session, bill_id: str, session_id: str, file_path: str) -> None:
    """Delete a bill's image once it has been read, and record that in the row.

    Never raises: failing to delete must not fail the user's request. With
    ``KEEP_UPLOADS`` on, the image and its path are kept.
    """
    if settings.keep_uploads:
        return
    try:
        delete_upload_file(file_path)
        clear_file_path(db, bill_id, session_id)
    except Exception:  # noqa: BLE001
        logger.exception("could not discard the image for bill %s", bill_id)
