"""Central configuration for PROGRAM 04 — THE REVIEW PIPELINE."""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


class Config:
    """Application configuration loaded safely from environment variables."""

    APP_TITLE = "PROGRAM 04 — THE REVIEW PIPELINE"
    APP_SUBTITLE = "AI-Assisted Code Review, Refactoring & Quality Scoring"

    BASE_DIR = BASE_DIR
    IS_VERCEL = bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV")) or not os.access(
        BASE_DIR, os.W_OK
    )
    _WRITABLE_ROOT = Path("/tmp/review-pipeline") if IS_VERCEL else BASE_DIR
    INSTANCE_DIR = _WRITABLE_ROOT / "instance"
    REPORTS_DIR = Path(os.environ.get("REPORTS_DIR", str(_WRITABLE_ROOT / "reports")))
    PROMPTS_DIR = BASE_DIR / "prompts"
    EXAMPLES_DIR = BASE_DIR / "examples"

    DATABASE_PATH = Path(
        os.environ.get("DATABASE_PATH", str(INSTANCE_DIR / "reviews.db"))
    )

    SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", "dev-local-review-pipeline-key")
    MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES", str(256 * 1024)))  # 256 KB
    MAX_CONTENT_LENGTH = MAX_UPLOAD_BYTES + 65536

    ALLOWED_EXTENSIONS = {".py", ".js"}
    EXTENSION_TO_LANGUAGE = {
        ".py": "python",
        ".js": "javascript",
    }

    OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "").strip()
    OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
    OPENAI_TIMEOUT_SECONDS = float(os.environ.get("OPENAI_TIMEOUT_SECONDS", "45"))

    # Quality scoring heuristic parameters (transparent and configurable)
    SEVERITY_WEIGHTS = {
        "Critical": 20.0,
        "High": 10.0,
        "Medium": 5.0,
        "Low": 2.0,
    }
    VALID_CATEGORIES = ("syntax", "logic", "security", "performance", "style")
    VALID_SEVERITIES = ("Low", "Medium", "High", "Critical")

    @classmethod
    def ensure_directories(cls) -> None:
        """Create required runtime directories if missing, falling back to /tmp if read-only."""
        try:
            cls.INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
            cls.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
            # Verify directory is actually writable (handles overlayfs edge cases)
            probe = cls.INSTANCE_DIR / ".write_check"
            probe.write_text("", encoding="utf-8")
            probe.unlink(missing_ok=True)
        except OSError:
            fallback_root = Path("/tmp/review-pipeline")
            cls.INSTANCE_DIR = fallback_root / "instance"
            cls.REPORTS_DIR = fallback_root / "reports"
            if not os.environ.get("DATABASE_PATH"):
                cls.DATABASE_PATH = cls.INSTANCE_DIR / "reviews.db"
            cls.INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
            cls.REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    @classmethod
    def is_openai_configured(cls) -> bool:
        """Return True if a non-placeholder OpenAI API key is set."""
        key = os.environ.get("OPENAI_API_KEY", cls.OPENAI_API_KEY).strip()
        return bool(key) and key != "your_openai_api_key_here"
