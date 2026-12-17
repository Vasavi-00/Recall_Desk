"""Centralized application configuration loaded from environment variables."""

from __future__ import annotations

import os
import secrets
from functools import lru_cache
from pathlib import Path
from typing import List

from dotenv import load_dotenv
from pydantic import BaseModel, Field


BASE_DIR = Path(__file__).resolve().parents[3]  # RecallDesk/
DATA_DIR = BASE_DIR / "data"
DEFAULT_ENV_PATH = BASE_DIR / ".env"

if DEFAULT_ENV_PATH.exists():
    load_dotenv(dotenv_path=DEFAULT_ENV_PATH, override=False)
else:
    load_dotenv(override=False)


def _parse_csv(raw: str | None, default: List[str]) -> List[str]:
    if not raw or not raw.strip():
        return [item.strip().rstrip("/") for item in default if item.strip()]
    return [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]


def _default_database_url() -> str:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    db_path = (DATA_DIR / "recalldesk.db").resolve()
    return f"sqlite:///{db_path.as_posix()}"


class Settings(BaseModel):
    """Typed runtime settings for RecallDesk."""

    app_name: str = "RecallDesk"
    app_version: str = "1.0.0"
    environment: str = Field(default_factory=lambda: os.getenv("ENVIRONMENT", "development"))
    debug: bool = Field(default_factory=lambda: os.getenv("DEBUG", "false").lower() == "true")

    # Groq LLM configuration
    groq_api_key: str | None = Field(default_factory=lambda: os.getenv("GROQ_API_KEY") or None)
    groq_model: str = Field(default_factory=lambda: os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"))
    groq_fallback_model: str = Field(
        default_factory=lambda: os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b")
    )
    groq_timeout_seconds: float = Field(
        default_factory=lambda: float(os.getenv("GROQ_TIMEOUT_SECONDS", "30.0"))
    )
    groq_max_retries: int = Field(
        default_factory=lambda: int(os.getenv("GROQ_MAX_RETRIES", "2"))
    )
    groq_temperature: float = Field(
        default_factory=lambda: float(os.getenv("GROQ_TEMPERATURE", "0.25"))
    )
    groq_max_tokens: int = Field(
        default_factory=lambda: int(os.getenv("GROQ_MAX_TOKENS", "4096"))
    )

    # Hindsight memory configuration
    hindsight_api_key: str | None = Field(default_factory=lambda: os.getenv("HINDSIGHT_API_KEY") or None)
    hindsight_base_url: str = Field(
        default_factory=lambda: os.getenv("HINDSIGHT_BASE_URL", "https://api.hindsight.ai")
    )
    hindsight_timeout_seconds: float = Field(
        default_factory=lambda: float(os.getenv("HINDSIGHT_TIMEOUT_SECONDS", "20.0"))
    )
    hindsight_max_retries: int = Field(
        default_factory=lambda: int(os.getenv("HINDSIGHT_MAX_RETRIES", "2"))
    )
    hindsight_recall_max_tokens: int = Field(
        default_factory=lambda: int(os.getenv("HINDSIGHT_RECALL_MAX_TOKENS", "2048"))
    )

    # Database configuration
    database_url: str = Field(
        default_factory=lambda: os.getenv("DATABASE_URL") or _default_database_url()
    )

    # Security and authentication
    jwt_secret_key: str = Field(
        default_factory=lambda: os.getenv("JWT_SECRET_KEY") or secrets.token_urlsafe(48)
    )
    jwt_secret_is_ephemeral: bool = Field(
        default_factory=lambda: not bool(os.getenv("JWT_SECRET_KEY"))
    )
    jwt_algorithm: str = "HS256"
    jwt_exp_minutes: int = Field(
        default_factory=lambda: int(os.getenv("JWT_EXP_MINUTES", str(60 * 24)))
    )

    # CORS & Rate Limiting
    cors_origins: List[str] = Field(
        default_factory=lambda: _parse_csv(
            os.getenv("CORS_ORIGINS"),
            [
                "http://localhost:5173",
                "http://127.0.0.1:5173",
                "http://localhost:3000",
                "https://recall-desk-liard.vercel.app",
            ],
        )
    )
    rate_limit_requests: int = Field(
        default_factory=lambda: int(os.getenv("RATE_LIMIT_REQUESTS", "60"))
    )
    rate_limit_window_seconds: int = Field(
        default_factory=lambda: int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60"))
    )

    # Retention policy
    audit_retention_days: int = Field(
        default_factory=lambda: int(os.getenv("AUDIT_RETENTION_DAYS", "90"))
    )

    # Multi-source knowledge research configuration
    enable_external_research: bool = Field(
        default_factory=lambda: os.getenv("ENABLE_EXTERNAL_RESEARCH", "true").lower() == "true"
    )
    research_timeout_seconds: float = Field(
        default_factory=lambda: float(os.getenv("RESEARCH_TIMEOUT_SECONDS", "1.8"))
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings."""
    return Settings()


def reset_settings_cache() -> None:
    """Clear settings cache (used in tests when env vars change)."""
    get_settings.cache_clear()
