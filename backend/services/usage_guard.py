"""Protects the free model quota (SCRUM-47).

Two guards on top of the per-minute counter in ``services.gemini``:

* a per-session limit on how many bills one visitor can have read per hour,
  so one person (or a script) cannot use up the quota everyone shares;
* a short-lived, per-session cache of readings, so uploading the same bill
  again (a retry, a demo rehearsal) does not spend another model call.

Both are kept in this process's memory only, and the cache holds nothing
that is not already saved in the user's history. "Delete all my data"
clears the session's cache entries too. They reset when the server restarts.
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections import OrderedDict, defaultdict, deque
from pathlib import Path

from config import settings
from models.bill import ExtractionResult


class UsageLimitError(Exception):
    """This session has used its share of model readings for now."""


_lock = threading.Lock()
_reads: dict[str, deque[float]] = defaultdict(deque)
_cache: "OrderedDict[tuple, tuple[float, ExtractionResult]]" = OrderedDict()

_WINDOW_SECONDS = 3600
_CACHE_TTL_SECONDS = 1800
_CACHE_MAX_ENTRIES = 200


def _reserve_read(session_id: str) -> None:
    limit = settings.session_reads_per_hour
    if limit <= 0:
        return
    now = time.monotonic()
    with _lock:
        window = _reads[session_id]
        while window and now - window[0] >= _WINDOW_SECONDS:
            window.popleft()
        if len(window) >= limit:
            minutes = max(1, int((_WINDOW_SECONDS - (now - window[0])) // 60) + 1)
            raise UsageLimitError(
                f"You have had {limit} bills read in the last hour, which is the limit for "
                f"now. Please try again in about {minutes} minute{'s' if minutes != 1 else ''}."
            )
        window.append(now)


def _key(session_id: str, file_path: str, prompt_version: str) -> tuple:
    digest = hashlib.sha256(Path(file_path).read_bytes()).hexdigest()
    return (session_id, digest, prompt_version, settings.gemini_model)


def read_bill(session_id: str, file_path: str, content_type: str, extract_fn, prompt_version: str):
    """Read a bill, from this session's cache if the same image was read recently.

    ``extract_fn`` is the extraction function (passed in so tests can replace it).
    Raises ``UsageLimitError`` before any model call when the session is over its limit.
    """
    key = _key(session_id, file_path, prompt_version)
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < _CACHE_TTL_SECONDS:
            _cache.move_to_end(key)
            return hit[1].model_copy(deep=True)

    _reserve_read(session_id)
    result = extract_fn(file_path=file_path, content_type=content_type)

    with _lock:
        _cache[key] = (time.monotonic(), result.model_copy(deep=True))
        _cache.move_to_end(key)
        while len(_cache) > _CACHE_MAX_ENTRIES:
            _cache.popitem(last=False)
    return result


def clear_session(session_id: str) -> None:
    """Forget a session's cached readings and its read count (delete-my-data)."""
    with _lock:
        for key in [k for k in _cache if k[0] == session_id]:
            del _cache[key]
        _reads.pop(session_id, None)


def reset_all() -> None:
    """Forget everything (tests)."""
    with _lock:
        _cache.clear()
        _reads.clear()
