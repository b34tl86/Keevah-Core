import logging
import os
from datetime import time
from pathlib import Path
from typing import Literal

from cryptography.fernet import Fernet
from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

log = logging.getLogger(__name__)
PROJECT_DIR = Path(__file__).resolve().parent.parent

# .env.example ships these so the file is self-explanatory; a real install must replace every one.
EXAMPLE_PREFIX = "change-me"
EXAMPLE_ADMIN_PASSWORD = "ChangeMe!2024Admin"
_SECRETS = ("jwt_secret_key", "internal_api_secret", "asterisk_ami_secret", "smtp_password")


def _anchored(value: str) -> str:
    """A relative path is from the Keevah folder, whatever directory the process was started in."""
    path = Path(value)
    return str(path if path.is_absolute() else PROJECT_DIR / path)


class Settings(BaseSettings):
    # Secrets are marked repr=False, and errors never echo what they were given: a printed Settings (a traceback,
    # a log line, a failing test) must not show a key or password.
    # KEEVAH_ENV_FILE names another file to read; empty reads none (the test suite sets it so, so it never sees a
    # developer's real .env).
    model_config = SettingsConfigDict(env_file=os.environ.get("KEEVAH_ENV_FILE", ".env") or None, extra="ignore",
                                      hide_input_in_errors=True)

    # Normally entered in the dashboard (first-run setup, or Settings > AI models), which keeps it encrypted in the
    # database and takes precedence (backend/services/gemini_key.py). This is the fallback: the packaged app and
    # manual installs set it here. Empty: no key yet.
    gemini_api_key: str = Field("", repr=False)
    # Google retires models; the System page's "Check Gemini models" confirms these still work.
    gemini_live_model: str = "gemini-3.8-live"
    gemini_summary_model: str = "gemini-3.5-flash"
    # Tried when the summary model is busy, retired or slow; empty means retry the main model.
    gemini_summary_fallback_model: str = "gemini-3.1-flash-lite"

    # Calmer voice detection on live calls (telephony.gemini_audio_bridge): fewer cut-offs from line noise. KEEVAH_CALM_VAD=0
    # (or false) turns it off if a real call shows it hurts.
    calm_vad: bool = Field(True, validation_alias=AliasChoices("KEEVAH_CALM_VAD", "calm_vad"))

    # Embeddings for the knowledge base; chunks remember the model (and size) that made them, so a change re-embeds.
    gemini_embedding_model: str = "gemini-embedding-001"
    # Passages scoring below this cosine similarity are not returned (a lookup finds nothing instead).
    knowledge_relevance_floor: float = 0.64  # measured 2026-10-26, 36 pairs: related 0.63-0.80, unanswered 0.47-0.68
    # Uploaded documents live here, encrypted.
    knowledge_dir: str = "data/knowledge"
    # Recordings of each organisation's AI notice (24 kHz PCM), written by the backend and played by the telephony
    # service, so both must see the same folder: a relative path is from the Keevah folder, whatever directory either
    # was started in. Remade on demand; not backed up.
    ai_notice_dir: str = "data/ai-notice"  # settings validate defaults too, so this is anchored as well
    # Waiting audio (Settings -> Waiting audio): each organisation's uploads, converted for phone lines, in
    # <folder>/<organisation id>/. Written by the backend and played by the telephony service, so a relative path is
    # from the Keevah folder, as above. Backed up.
    waiting_audio_dir: str = "data/waiting-audio"
    recordings_dir: str = "data/recordings"  # call recordings (#32), encrypted, per organisation

    jwt_secret_key: str = Field(min_length=32, repr=False)
    db_encrypt_key: str = Field(repr=False)
    internal_api_secret: str = Field(min_length=16, repr=False)
    # /internal/* only answers callers on these addresses (run uvicorn with --proxy-headers
    # behind Nginx so proxied requests carry the real client IP and are refused).
    internal_allowed_clients: list[str] = ["127.0.0.1", "::1"]

    database_url: str = Field("sqlite:///./keevah.db", repr=False)  # a server database's URL carries its password
    environment: Literal["development", "production"] = "development"
    backend_url: str = "http://127.0.0.1:8000"
    # The address people reach the dashboard on; links in emails and alerts are built from it. Empty: no links.
    public_base_url: str = ""
    # Held by the one process that runs the timed jobs (retention, checks, backups). A relative path is from the
    # Keevah folder, so every process takes the same lock whatever directory it was started in.
    scheduler_lock_file: str = "data/scheduler.lock"
    # Webhooks (issue #40) never go to private, loopback or link-local addresses. Set true only on a development
    # machine, to try a webhook against a receiver on this computer or network.
    webhooks_allow_private_targets: bool = False
    # The telephony log, and call records the telephony service couldn't deliver to the backend (failed_ingest/).
    # A relative path is from the Keevah folder; the packaged app points it into its data folder.
    log_dir: str = "logs"
    # DEBUG, INFO, WARNING, ERROR or CRITICAL; empty: INFO. Keys and passwords are taken out of every log line
    # whatever the level (backend/log_safety.py).
    log_level: str = ""

    # Backups: set in Settings → Backups (backend/services/backup/options.py); these are the fallback until saved
    # there. The archive is encrypted to this age public key; its private key never comes near the server.
    # A folder or mounted NAS that already exists (owned by the service user, mode 700); relative: from the Keevah
    # folder. Empty: backups are off.
    backup_dir: str = ""
    # How many archives backup_dir keeps (a count, not days): older ones are deleted after each successful backup.
    backup_keep: int = Field(14, ge=1)
    backup_time: time = time(2, 30)  # the nightly run, server local time ("HH:MM")
    backup_age_recipient: str = ""  # age1…

    # The one-time code the dashboard's first-run page asks for before it creates the first super admin; the
    # installer makes one and prints it with the link. Empty: only a visitor on this computer (127.0.0.1) may.
    # Useless once a super admin exists.
    setup_code: str = Field("", repr=False)

    super_admin_email: str | None = None
    super_admin_password: str | None = Field(None, repr=False)
    super_admin_name: str = "System Administrator"

    asterisk_ami_host: str = "127.0.0.1"
    asterisk_ami_port: int = 5038
    asterisk_ami_username: str = ""
    asterisk_ami_secret: str = Field("", repr=False)

    # A folder in Asterisk's configuration (/etc/asterisk/keevah) where Keevah writes each organisation's trunk and
    # route from the dashboard (backend/services/asterisk_config.py). Asterisk's pjsip.conf and extensions.conf
    # #include the files, and the installer's keevah-asterisk-reload.path unit reloads Asterisk when they change.
    # Empty: Keevah leaves Asterisk's configuration alone (set it up by hand from asterisk/*.example).
    asterisk_config_dir: str = ""
    # Updating from System health (set by scripts/install.sh): root's folder for the updater's status and log, with
    # a request/ folder the backend writes. Empty: this installation is updated by hand.
    update_dir: str = ""

    fastagi_host: str = "127.0.0.1"
    telephony_enabled: bool = True  # false: the telephony service is off on purpose (the Mac and Windows packages)
    fastagi_port: int = 4573
    audiosocket_host: str = "127.0.0.1"
    audiosocket_port: int = 9092
    # The dashboard's commands to a call in progress (staff taking a live call), loopback only.
    telephony_control_port: int = 4580

    # Global SMTP defaults (used if tenant does not configure custom SMTP server)
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = Field(None, repr=False)
    smtp_from_email: str | None = None
    smtp_use_tls: bool = True

    # Whether the session, refresh, CSRF and sign-in-step cookies are Secure. None follows ENVIRONMENT=production.
    # Set false for a production install served over plain http (the packaged app on 127.0.0.1); keep it on behind HTTPS.
    cookie_secure: bool | None = None

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def cookies_secure(self) -> bool:
        """The one answer for every cookie and the CSRF middleware."""
        return self.is_production if self.cookie_secure is None else self.cookie_secure

    @field_validator("ai_notice_dir", "waiting_audio_dir", "recordings_dir", "scheduler_lock_file", "log_dir")
    @classmethod
    def _from_the_project_folder(cls, value: str) -> str:
        return _anchored(value)

    @field_validator("log_level")
    @classmethod
    def _a_log_level(cls, value: str) -> str:
        value = value.strip().upper()
        if value and value not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
            raise ValueError("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL (or empty for INFO)")
        return value

    @field_validator("backup_dir")
    @classmethod
    def _backup_folder_from_the_project_folder(cls, value: str) -> str:
        value = value.strip()
        return _anchored(value) if value else ""  # empty stays off: never the Keevah folder itself

    @field_validator("db_encrypt_key")
    @classmethod
    def _real_fernet_key(cls, value: str) -> str:
        # Checked here so a bad key fails at start-up, not at the first encrypted save.
        try:
            Fernet(value.encode())
        except (ValueError, TypeError):
            raise ValueError("DB_ENCRYPT_KEY must be a Fernet key. Generate one with: python -c "
                             "\"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\"") from None
        return value

    @model_validator(mode="after")
    def _no_example_secrets(self) -> "Settings":
        found = [name.upper() for name in _SECRETS if (getattr(self, name) or "").lower().startswith(EXAMPLE_PREFIX)]
        if self.super_admin_password == EXAMPLE_ADMIN_PASSWORD:
            found.append("SUPER_ADMIN_PASSWORD")  # published in .env.example, so anyone could sign in with it
        if found:
            message = "Replace these example values from .env.example: " + ", ".join(found)
            if self.is_production:
                raise ValueError(message)
            log.warning("%s (refused when ENVIRONMENT=production)", message)
        return self


settings = Settings()
