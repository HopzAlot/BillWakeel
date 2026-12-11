
"""Application settings, loaded once from environment / .env file.

Other modules import the singleton:
    from config import settings
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# Load .env from the project root
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


class Settings:
    """Application configuration loaded from environment variables."""

    def __init__(self) -> None:
        self.google_api_key: str = os.getenv("GOOGLE_API_KEY", "")
        self.gemini_model: str = os.getenv(
            "GEMINI_MODEL", "gemini-3.5-flash-lite"
        )
        # Free-tier calls per minute for the default model.
        self.gemini_rpm: int = int(os.getenv("GEMINI_RPM", "15"))
        # Privacy (SCRUM-48): the uploaded image is deleted once the bill has
        # been read, and an image never read is deleted after this many minutes.
        # KEEP_UPLOADS=1 keeps images (developers, evaluation runs).
        self.keep_uploads: bool = os.getenv("KEEP_UPLOADS", "").lower() in {"1", "true", "yes"}
        self.upload_retention_minutes: int = int(os.getenv("UPLOAD_RETENTION_MINUTES", "120"))
        # Free-tier guards (SCRUM-47). GEMINI_RPD: model calls per day this process
        # will make (0 = no limit); the default keeps a margin under the free tier's
        # 500 a day for the default model. SESSION_READS_PER_HOUR: bills one session
        # may have read per hour (0 = no limit).
        self.gemini_rpd: int = int(os.getenv("GEMINI_RPD", "450"))
        self.session_reads_per_hour: int = int(os.getenv("SESSION_READS_PER_HOUR", "20"))
        # Seconds to wait for one model call before giving up (SCRUM-41). Without
        # a limit a stalled call holds the request open indefinitely.
        self.gemini_timeout_seconds: float = float(
            os.getenv("GEMINI_TIMEOUT_SECONDS", "45")
        )
        self.frontend_origin: str = os.getenv(
            "FRONTEND_ORIGIN", "http://localhost:5173"
        )
        self.max_upload_mb: int = int(
            os.getenv("MAX_UPLOAD_MB", "10")
        )
        self.upload_dir: str = os.getenv(
            "UPLOAD_DIR", "data/uploads"
        )

        # Uppercase aliases for compatibility with existing code
        self.GOOGLE_API_KEY = self.google_api_key
        self.GEMINI_MODEL = self.gemini_model
        self.FRONTEND_ORIGIN = self.frontend_origin
        self.MAX_UPLOAD_MB = self.max_upload_mb
        self.UPLOAD_DIR = self.upload_dir


settings = Settings()
