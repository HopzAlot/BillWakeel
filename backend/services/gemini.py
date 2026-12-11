"""Single place that builds the Gemini client, knows the model name, and
turns SDK errors into GeminiError. Agents call get_llm() - don't import
langchain_google_genai or read env vars directly.
"""

import threading
import time
from collections import deque

from google.genai.errors import ServerError
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError
from pydantic import ValidationError

from config import settings

RETRY_ATTEMPTS = 1
RETRY_WAIT_SECONDS = 2


class GeminiError(Exception):
    """Client setup or call failure. Callers map this to an HTTP 502."""


# Start times of this process's calls in the last minute.
_recent_calls: deque[float] = deque()
_calls_lock = threading.Lock()

# Calls made today (UTC) by this process, for the daily limit (SCRUM-47).
_day_count = {"day": None, "calls": 0}


def _reserve_call() -> None:
    """Refuse a call that would exceed the per-minute limit.

    It fails at once rather than waiting: the endpoints call Gemini
    synchronously, so sleeping here would stall the whole server. Per
    process only. Also enforces the daily limit (``GEMINI_RPD``), which
    resets at midnight UTC or when the server restarts.
    """
    with _calls_lock:
        now = time.monotonic()
        while _recent_calls and now - _recent_calls[0] >= 60:
            _recent_calls.popleft()
        if len(_recent_calls) >= settings.gemini_rpm:
            raise GeminiError(
                f"Gemini rate limit of {settings.gemini_rpm} calls a minute reached; "
                "try again shortly."
            )
        if settings.gemini_rpd > 0:
            today = time.strftime("%Y-%m-%d", time.gmtime())
            if _day_count["day"] != today:
                _day_count["day"], _day_count["calls"] = today, 0
            if _day_count["calls"] >= settings.gemini_rpd:
                raise GeminiError(
                    f"Gemini daily rate limit of {settings.gemini_rpd} calls reached; "
                    "try again tomorrow."
                )
            _day_count["calls"] += 1
        _recent_calls.append(now)


def get_llm(temperature: float = 0.0) -> ChatGoogleGenerativeAI:
    """Build a Gemini client. Use temperature 0 for extraction (repeatable reads)."""
    if not settings.google_api_key:
        raise GeminiError(
            "No Gemini API key found. Set GOOGLE_API_KEY in your .env file."
        )

    try:
        return ChatGoogleGenerativeAI(
            model=settings.gemini_model,
            google_api_key=settings.google_api_key,
            temperature=temperature,
        )
    except ValidationError as e:
        raise GeminiError(f"Could not configure the Gemini client: {e}") from e


def extract_text(message) -> str:
    """Normalize response.content to plain text - Gemini 3 returns a list of
    parts (text + a thought-signature blob) instead of a str."""
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(
        part.get("text", "")
        for part in content
        if isinstance(part, dict) and part.get("type") == "text"
    )


def invoke_with_retry(llm: ChatGoogleGenerativeAI, prompt):
    """Retry once on a 5xx. 4xx failures (bad key, quota, model not found)
    aren't retried - a second attempt won't fix those."""
    for attempt in range(RETRY_ATTEMPTS + 1):
        _reserve_call()
        try:
            return llm.invoke(prompt)
        except ServerError as e:
            if attempt < RETRY_ATTEMPTS:
                time.sleep(RETRY_WAIT_SECONDS)
                continue
            raise GeminiError(f"Gemini server error after retry: {e}") from e
        except ChatGoogleGenerativeAIError as e:
            raise GeminiError(f"Gemini call failed: {e}") from e
