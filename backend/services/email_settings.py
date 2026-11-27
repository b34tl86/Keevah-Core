"""The platform's email server, used for every organisation's call-summary emails.

A super admin saves it on the System page (stored as SystemSetting "email_settings"); until then the SMTP_*
values in .env are used. Each organisation chooses its own recipient in Reception settings.
"""
import logging
from typing import Annotated

from cryptography.fernet import InvalidToken
from pydantic import BaseModel, ConfigDict, EmailStr, StringConstraints, field_validator
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models import SystemSetting, User
from backend.schemas.common import STRICT_INPUT, Hostname, Port
from backend.services.crypto import decrypt_secret, encrypt_value

log = logging.getLogger(__name__)
KEY = "email_settings"


class SystemEmailSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    smtp_host: str | None = None
    smtp_port: int | None = 587
    smtp_username: str | None = None
    smtp_from_email: str | None = None
    smtp_use_tls: bool = True
    has_smtp_password: bool = False
    # Read only: whether mail goes out encrypted (is_encrypted). Scheduled reports are not sent without it.
    encrypted: bool = True


class SystemEmailSettingsUpdate(BaseModel):
    model_config = STRICT_INPUT

    smtp_host: Hostname | None = None
    smtp_port: Port = 587
    smtp_username: Annotated[str, StringConstraints(max_length=255)] | None = None
    smtp_password: Annotated[str, StringConstraints(max_length=256)] | None = None  # None keeps it; "" removes it
    smtp_from_email: EmailStr | None = None
    smtp_use_tls: bool = True

    @field_validator("smtp_host", "smtp_username", "smtp_from_email", mode="before")
    @classmethod
    def _blank_is_none(cls, v: object) -> object:
        return None if isinstance(v, str) and not v.strip() else v


def get_raw_email_settings(db: Session) -> dict:
    row = db.get(SystemSetting, KEY)
    if row is None:
        # Fall back to environment variable settings
        return {
            "smtp_host": settings.smtp_host or None,
            "smtp_port": settings.smtp_port or 587,
            "smtp_username": settings.smtp_username or None,
            "smtp_password_enc": encrypt_value(settings.smtp_password) if settings.smtp_password else None,
            "smtp_from_email": settings.smtp_from_email or None,
            "smtp_use_tls": settings.smtp_use_tls,
        }
    return dict(row.value)


def get_email_settings(db: Session) -> SystemEmailSettings:
    raw = get_raw_email_settings(db)
    from backend.services.email_service import SmtpConfig, is_encrypted  # email_service imports this module

    has_pwd = bool(raw.get("smtp_password_enc"))
    port, use_tls = raw.get("smtp_port", 587), bool(raw.get("smtp_use_tls", True))
    return SystemEmailSettings(
        encrypted=is_encrypted(SmtpConfig("", port, None, None, "", use_tls)),
        smtp_host=raw.get("smtp_host"),
        smtp_port=raw.get("smtp_port", 587),
        smtp_username=raw.get("smtp_username"),
        smtp_from_email=raw.get("smtp_from_email"),
        smtp_use_tls=bool(raw.get("smtp_use_tls", True)),
        has_smtp_password=has_pwd,
    )


def save_email_settings(
    db: Session, update: SystemEmailSettingsUpdate, actor: User
) -> SystemEmailSettings:
    current_raw = get_raw_email_settings(db)
    previous = get_email_settings(db)

    # Resolve password: new if given, else keep previous enc
    enc_pwd = current_raw.get("smtp_password_enc")
    if update.smtp_password is not None:
        stripped = update.smtp_password.strip()
        if stripped:
            enc_pwd = encrypt_value(stripped)
        elif update.smtp_password == "":
            enc_pwd = None

    data = {
        "smtp_host": update.smtp_host.strip() if update.smtp_host else None,
        "smtp_port": update.smtp_port,
        "smtp_username": update.smtp_username.strip() if update.smtp_username else None,
        "smtp_password_enc": enc_pwd,
        "smtp_from_email": update.smtp_from_email.strip() if update.smtp_from_email else None,
        "smtp_use_tls": update.smtp_use_tls,
    }

    row = db.get(SystemSetting, KEY)
    if row is None:
        db.add(SystemSetting(key=KEY, value=data, updated_by=actor.id))
    else:
        row.value = data
        row.updated_by = actor.id

    return previous


def get_decrypted_smtp_password(raw: dict) -> str | None:
    enc = raw.get("smtp_password_enc")
    if not enc:
        return None
    try:
        return decrypt_secret(enc)
    except InvalidToken:
        log.warning("Failed to decrypt system SMTP password")
        return None

