from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # Core metadata
    PROJECT_NAME: str = "LEVELUP AI"
    ENV: str = "development"
    DEBUG: bool = True

    # Database
    DATABASE_URL: str = "sqlite:///./levelup.db"

    # JWT Authentication
    JWT_SECRET_KEY: str = "default_secret_key_change_in_production"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Caching & Worker broker
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_MAX_CONNECTIONS: int = 20
    REDIS_SOCKET_CONNECT_TIMEOUT: float = 0.5
    REDIS_SOCKET_TIMEOUT: float = 0.5

    # Scheduler control (disabled by default to avoid duplicate jobs across multi-worker API servers)
    ENABLE_SCHEDULER: bool = False

    # Transactional Outbox (ADR-015): when True, UoW persists events atomically
    # into outbox_events and the dedicated scheduler worker relays them via SKIP LOCKED.
    OUTBOX_ENABLED: bool = False
    OUTBOX_MAX_ATTEMPTS: int = 5

    # Player-to-player trading (Sprint 7 Module 2)
    TRADE_EXPIRATION_HOURS: int = 24

    # Social & Guild Foundation (Sprint 7 Module 4)
    GUILD_INVITATION_EXPIRATION_HOURS: int = 72
    GUILD_MAX_MEMBERS_DEFAULT: int = 50
    GUILD_MAX_MEMBERS_LIMIT: int = 200
    SOCIAL_RATE_LIMIT_PER_MINUTE: int = 30

    # CORS Configuration
    ALLOWED_ORIGINS: str = ""

    # Logging levels
    LOG_LEVEL: str = "INFO"

    INSECURE_DEFAULT_SECRETS: tuple[str, ...] = (
        "default_secret_key_change_in_production",
        "SuperSecretJwtSigningKeyForDevelopmentPurposesOnly9876",
        "changeme",
        "secret",
    )

    def validate_security_settings(self) -> None:
        """Fail fast if an insecure or weak JWT signing secret is used outside dev/test."""
        env_normalized = self.ENV.strip().lower()
        if env_normalized in ("development", "dev", "test", "testing"):
            return
        secret = (self.JWT_SECRET_KEY or "").strip()
        if not secret or secret in self.INSECURE_DEFAULT_SECRETS:
            raise RuntimeError(
                "Insecure JWT_SECRET_KEY configured for non-development environment. "
                "Set a strong unique JWT_SECRET_KEY environment variable."
            )
        if len(secret) < 32:
            raise RuntimeError(
                "JWT_SECRET_KEY is too short for non-development environment "
                "(minimum 32 characters required)."
            )

    @property
    def parsed_cors_origins(self) -> List[str]:
        if not self.ALLOWED_ORIGINS:
            return []
        return [origin.strip() for origin in self.ALLOWED_ORIGINS.split(",") if origin.strip()]


settings = Settings()
