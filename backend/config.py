from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gemini_api_key: str
    # Google retires models; the System page's "Check Gemini models" confirms these still work.
    gemini_live_model: str = "gemini-3.8-live"
    gemini_summary_model: str = "gemini-3.5-flash"
    # Tried when the summary model is busy, retired or slow; empty means retry the main model.
    gemini_summary_fallback_model: str = "gemini-3.1-flash-lite"

    jwt_secret_key: str = Field(min_length=32)
    db_encrypt_key: str
    internal_api_secret: str = Field(min_length=16)
    # /internal/* only answers callers on these addresses (run uvicorn with --proxy-headers
    # behind Nginx so proxied requests carry the real client IP and are refused).
    internal_allowed_clients: list[str] = ["127.0.0.1", "::1"]

    database_url: str = "sqlite:///./keevah.db"
    environment: Literal["development", "production"] = "development"
    backend_url: str = "http://127.0.0.1:8000"

    super_admin_email: str | None = None
    super_admin_password: str | None = None
    super_admin_name: str = "System Administrator"

    asterisk_ami_host: str = "127.0.0.1"
    asterisk_ami_port: int = 5038
    asterisk_ami_username: str = ""
    asterisk_ami_secret: str = ""

    fastagi_host: str = "127.0.0.1"
    fastagi_port: int = 4573
    audiosocket_host: str = "127.0.0.1"
    audiosocket_port: int = 9092
    whisper_sound_dir: str = "/var/lib/asterisk/sounds/ai-whisper"

    # Global SMTP defaults (used if tenant does not configure custom SMTP server)
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str | None = None
    smtp_use_tls: bool = True

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


settings = Settings()
