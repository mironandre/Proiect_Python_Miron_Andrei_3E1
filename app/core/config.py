"""Typed application settings loaded from the environment (§2.4)."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_WEAK_KEY_PREFIX = "change-me"


class Settings(BaseSettings):
    """Application configuration. Every field maps to an upper-case env variable."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    APP_NAME: str = "Motion Rehab API"
    ENVIRONMENT: Literal["development", "test", "production"] = "development"
    DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"

    DATABASE_URL: str = "sqlite+aiosqlite:///./motion_rehab.db"

    SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    BCRYPT_ROUNDS: int = 12

    CORS_ORIGINS: list[str] = ["http://localhost:3000", "http://localhost:5173"]

    FIRST_ADMIN_EMAIL: str = "admin@example.com"
    FIRST_ADMIN_PASSWORD: str = "ChangeMe123"

    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: Literal["console", "json"] = "console"

    TRACE_STORAGE_DIR: str = "./data/traces"
    PURGE_RAW_BATCHES_AFTER_ANALYSIS: bool = False

    MAX_BODY_BYTES: int = 5_000_000
    MAX_FRAMES_PER_BATCH: int = 600
    MAX_FRAMES_PER_SESSION: int = 60_000
    SESSION_IDLE_TIMEOUT_MINUTES: int = 30

    MIN_LANDMARK_VISIBILITY: float = 0.5
    MAX_GAP_MS: int = 300
    MIN_EFFECTIVE_FPS: int = 10
    MIN_USABLE_FRAMES: int = 30
    QUALITY_WARNING_RATIO: float = 0.4
    MAX_LOW_CONFIDENCE_RATIO: float = 0.6
    BATCH_MAX_DROP_RATIO: float = 0.2

    TARGET_FS_HZ: int = 30
    FILTER_METHOD: Literal["savgol", "butterworth", "none"] = "savgol"
    SG_WINDOW_SAMPLES: int = 9
    SG_POLYORDER: int = 3
    BUTTER_ORDER: int = 2
    BUTTER_CUTOFF_HZ: float = 6.0

    MIN_PEAK_DISTANCE_MS: int = 500
    SET_GAP_MS: int = 4000
    REP_ONSET_FRACTION: float = 0.10
    DEVIATION_MERGE_GAP_MS: int = 200
    WS_HEARTBEAT_SECONDS: int = 25

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _split_cors(cls, value: object) -> object:
        """Accept a comma-separated string in addition to a JSON list."""
        if isinstance(value, str):
            stripped = value.strip()
            if stripped and not stripped.startswith("["):
                return [item.strip() for item in stripped.split(",") if item.strip()]
        return value

    @model_validator(mode="after")
    def _validate_secret_key(self) -> Settings:
        """Refuse to boot in production with a weak or default secret key."""
        if self.ENVIRONMENT == "production":
            key = self.SECRET_KEY or ""
            if len(key) < 32 or key.startswith(_WEAK_KEY_PREFIX):
                raise ValueError(
                    "SECRET_KEY must be at least 32 characters and not a default "
                    "placeholder in the production environment."
                )
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the cached application settings instance."""
    return Settings()
