"""Backup settings from the dashboard (Settings → Backups), kept as SystemSetting "backup_settings".

Until a super admin saves them, the .env values are used (BACKUP_DIR, BACKUP_AGE_RECIPIENT, BACKUP_KEEP,
BACKUP_TIME), so servers set up before keep working. Location passwords and keys are stored encrypted (`*_enc`)
and never sent back: the API says only whether one is saved. On a save, a secret left out (None) keeps the saved
one when the kind of location stays the same, and "" removes it.

`current_target(db)` is the one place that turns these settings into where backups go.
"""
import logging
import re
from datetime import UTC, datetime, time, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cryptography.fernet import InvalidToken
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models import SystemSetting, User
from backend.schemas.common import STRICT_INPUT, Hostname, LowerEmail, Port
from backend.services.crypto import decrypt_secret, decrypt_value, encrypt_value

log = logging.getLogger(__name__)
KEY = "backup_settings"
SECRET_FIELDS = {"smb": "password", "s3": "secret_access_key"}  # each kept as <name>_enc

SubPath = Annotated[str, StringConstraints(strip_whitespace=True, max_length=255,
                                           pattern=r"^(?:[^\\/:*?\"<>|\x00-\x1f]+(?:/[^\\/:*?\"<>|\x00-\x1f]+)*)?$")]
ShareName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80,
                                             pattern=r"^[^\\/:*?\"<>|\x00-\x1f]+$")]
Bucket = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[a-z0-9][a-z0-9.\-]{1,61}[a-z0-9]$")]
Endpoint = Annotated[str, StringConstraints(strip_whitespace=True, max_length=255,
                                            pattern=r"^(?:https?://[A-Za-z0-9.\-]+(?::\d{1,5})?/?)?$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)]
Secret = Annotated[str, StringConstraints(max_length=512)]
Clock = Annotated[str, StringConstraints(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]


def _no_climbing(value: str) -> str:
    if any(part in (".", "..") for part in value.split("/")):
        raise ValueError("A folder name can't be . or ..")
    return value


# ------------------------------------------------------------------ what the API sends


class FolderLocation(BaseModel):
    kind: Literal["folder"] = "folder"
    path: str


class SmbLocation(BaseModel):
    kind: Literal["smb"] = "smb"
    server: str
    port: int = 445
    share: str
    folder: str = ""
    username: str = ""
    has_password: bool = False


class S3Location(BaseModel):
    kind: Literal["s3"] = "s3"
    endpoint: str = ""
    region: str = ""
    bucket: str
    prefix: str = ""
    access_key_id: str = ""
    has_secret_access_key: bool = False


Location = Annotated[FolderLocation | SmbLocation | S3Location, Field(discriminator="kind")]


class Schedule(BaseModel):
    model_config = STRICT_INPUT

    every: Literal["day", "week", "month"] = "day"
    at: Clock = "02:30"
    weekday: int = Field(0, ge=0, le=6)  # Monday 0, for weekly runs
    monthday: int = Field(1, ge=1, le=28)  # for monthly runs; 28 so every month has it
    time_zone: Annotated[str, StringConstraints(max_length=64)] = ""  # empty: the server's own time

    @field_validator("time_zone")
    @classmethod
    def _known_zone(cls, value: str) -> str:
        if value:
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError):
                raise ValueError("Pick a time zone from the list.") from None
        return value


class Keep(BaseModel):
    model_config = STRICT_INPUT

    by: Literal["count", "days"] = "count"
    count: int = Field(14, ge=1, le=1000)
    days: int = Field(30, ge=1, le=3650)


class Notify(BaseModel):
    model_config = STRICT_INPUT

    to: list[LowerEmail] = Field(default_factory=list, max_length=20)  # empty: every super admin
    failures_only: bool = True


class BackupSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location: Location | None
    age_recipient: str
    schedule: Schedule
    keep: Keep
    notify: Notify
    source: Literal["dashboard", "server"]  # server: still the .env values
    configured: bool


# ------------------------------------------------------------------ what a super admin sends


class FolderLocationIn(BaseModel):
    model_config = STRICT_INPUT

    kind: Literal["folder"]
    path: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1024)]

    @field_validator("path")
    @classmethod
    def _absolute(cls, value: str) -> str:
        if not (value.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", value) or value.startswith("\\\\")):
            raise ValueError("Enter the folder's full path, starting with / (or a drive letter on Windows).")
        return value


class SmbLocationIn(BaseModel):
    model_config = STRICT_INPUT

    kind: Literal["smb"]
    server: Hostname
    port: Port = 445
    share: ShareName
    folder: SubPath = ""
    username: Text = ""
    password: Secret | None = None  # None keeps the saved one; "" removes it

    _folder = field_validator("folder")(_no_climbing)


class S3LocationIn(BaseModel):
    model_config = STRICT_INPUT

    kind: Literal["s3"]
    endpoint: Endpoint = ""  # empty: Amazon S3
    region: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40, pattern=r"^[a-z0-9\-]*$")] = ""
    bucket: Bucket
    prefix: SubPath = ""
    access_key_id: Text
    secret_access_key: Secret | None = None

    _prefix = field_validator("prefix")(_no_climbing)


LocationIn = Annotated[FolderLocationIn | SmbLocationIn | S3LocationIn, Field(discriminator="kind")]


class LocationTest(BaseModel):
    model_config = STRICT_INPUT

    location: LocationIn


class BackupSettingsUpdate(BaseModel):
    model_config = STRICT_INPUT

    location: LocationIn
    age_recipient: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    schedule: Schedule
    keep: Keep
    notify: Notify

    @field_validator("age_recipient")
    @classmethod
    def _age_key(cls, value: str) -> str:
        from pyrage import RecipientError, x25519

        try:
            x25519.Recipient.from_str(value)
        except RecipientError:
            raise ValueError("That isn't an age public key (one starts with age1).") from None
        return value


# ------------------------------------------------------------------ stored form


def _env_raw() -> dict:
    path = settings.backup_dir.strip()
    return {
        "location": {"kind": "folder", "path": path} if path else None,
        "age_recipient": settings.backup_age_recipient.strip(),
        "schedule": {"every": "day", "at": settings.backup_time.strftime("%H:%M"), "weekday": 0, "monthday": 1,
                     "time_zone": ""},
        "keep": {"by": "count", "count": settings.backup_keep, "days": 30},
        "notify": {"to": [], "failures_only": True},
        "source": "server",
    }


def raw(db: Session | None) -> dict:
    """The stored settings, secrets still encrypted; the .env values when none are saved (or no database)."""
    if db is not None:
        try:
            row = db.get(SystemSetting, KEY)
        except SQLAlchemyError:
            row = None
        if row is not None and isinstance(row.value, dict):
            return {**row.value, "source": "dashboard"}
    return _env_raw()


def public_location(location: dict | None) -> dict | None:
    """A stored location as the API shows it: secrets only as has_<name>."""
    if not location:
        return None
    shown = {k: v for k, v in location.items() if not k.endswith("_enc")}
    secret = SECRET_FIELDS.get(location.get("kind"))
    if secret:
        shown[f"has_{secret}"] = bool(location.get(f"{secret}_enc"))
    return shown


def read(db: Session | None) -> BackupSettings:
    data = raw(db)
    location = public_location(data.get("location"))
    return BackupSettings(
        location=location, age_recipient=data.get("age_recipient") or "",
        schedule=Schedule.model_validate(data.get("schedule") or {}, strict=False),
        keep=Keep.model_validate(data.get("keep") or {}, strict=False),
        notify=Notify.model_validate(data.get("notify") or {}, strict=False),
        source=data.get("source", "server"), configured=bool(location and data.get("age_recipient")))


def configured(db: Session | None) -> bool:
    data = raw(db)
    return bool(data.get("location") and data.get("age_recipient"))


def stored_location(update, current: dict | None) -> dict:
    """The location to store for `update` (a *LocationIn): secrets encrypted, a left-out one kept from `current`
    when it's the same kind of location."""
    data = update.model_dump()
    secret = SECRET_FIELDS.get(update.kind)
    if secret:
        given = data.pop(secret)
        if given is None:
            kept = current.get(f"{secret}_enc") if current and current.get("kind") == update.kind else None
            data[f"{secret}_enc"] = kept
        else:
            data[f"{secret}_enc"] = encrypt_value(given) if given else None
    return data


def same_place(a: dict | None, b: dict | None) -> bool:
    """Whether two stored locations are the same place (secrets aside)."""
    if not a or not b:
        return a == b
    strip = lambda loc: {k: v for k, v in loc.items() if not k.endswith("_enc")}  # noqa: E731
    return strip(a) == strip(b)


def save(db: Session, update: BackupSettingsUpdate, location: dict, actor: User) -> dict:
    """Store the settings (location already resolved by stored_location). Returns the previous stored settings."""
    previous = raw(db)
    value = {"location": location, "age_recipient": update.age_recipient,
             "schedule": update.schedule.model_dump(), "keep": update.keep.model_dump(),
             "notify": update.notify.model_dump()}
    if previous.get("location") and not same_place(previous.get("location"), location):
        value["previous_location"] = previous["location"]
    elif previous.get("previous_location"):
        value["previous_location"] = previous["previous_location"]
    row = db.get(SystemSetting, KEY)
    if row is None:
        db.add(SystemSetting(key=KEY, value=value, updated_by=actor.id))
    else:
        row.value = value
        row.updated_by = actor.id
    db.flush()  # read back at once (sessions don't autoflush)
    return previous


def audit_view(data: dict) -> dict:
    """What the audit log records about the settings: never a secret, only whether one is saved."""
    return {"location": public_location(data.get("location")), "age_recipient": data.get("age_recipient"),
            "schedule": data.get("schedule"), "keep": data.get("keep"), "notify": data.get("notify")}


# ------------------------------------------------------------------ targets


def _secret(location: dict, name: str) -> str:
    enc = location.get(f"{name}_enc")
    if not enc:
        return ""
    try:
        return decrypt_secret(enc)
    except InvalidToken:
        from backend.services.backup.targets import LocationUnreachable

        raise LocationUnreachable("The saved backup location password can't be read (this server's key changed, "
                                  "for example after moving servers). Enter it again in Settings → Backups.") from None


def target_for(location: dict):
    """The target for a stored location."""
    from pathlib import Path

    from backend.services.backup.targets import FolderTarget, S3Target, SmbTarget

    kind = location.get("kind")
    if kind == "folder":
        return FolderTarget(Path(location["path"]))
    if kind == "smb":
        return SmbTarget(location["server"], location["share"], location.get("folder", ""),
                         location.get("username", ""), _secret(location, "password"), int(location.get("port", 445)))
    if kind == "s3":
        return S3Target(location["bucket"], location.get("prefix", ""), location.get("access_key_id", ""),
                        _secret(location, "secret_access_key"), location.get("endpoint", ""),
                        location.get("region", ""))
    raise ValueError(f"Unknown backup location kind {kind!r}")


def current_target_from(data: dict):
    location = data.get("location")
    return target_for(location) if location else None


def current_target(db: Session | None):
    """Where backups go now, or None when no location is set."""
    return current_target_from(raw(db))


def unreadable_secret(db: Session) -> bool:
    """A saved location secret this server's key can't open (re-enter after moving servers)."""
    location = raw(db).get("location") or {}
    if raw(db).get("source") != "dashboard":
        return False
    secret = SECRET_FIELDS.get(location.get("kind"))
    enc = location.get(f"{secret}_enc") if secret else None
    if not enc:
        return False
    try:
        decrypt_value(enc)
    except InvalidToken:
        return True
    return False


# ------------------------------------------------------------------ the schedule


def zone(schedule: dict):
    name = (schedule or {}).get("time_zone") or ""
    try:
        return ZoneInfo(name) if name else None
    except (ZoneInfoNotFoundError, ValueError):
        return None


def next_run(schedule: dict, after: datetime) -> datetime:
    """The first scheduled run strictly after `after` (naive server local time, as the scheduler keeps it), for a
    daily, weekly or monthly schedule at a time in a time zone (empty: the server's own)."""
    s = Schedule.model_validate(schedule or {}, strict=False)
    hour, minute = (int(x) for x in s.at.split(":"))
    tz = zone(schedule)
    local_after = after.astimezone()  # naive is server local time
    start = local_after.astimezone(tz) if tz else local_after
    day = start.date()
    for _ in range(0, 400):
        if (s.every == "day" or (s.every == "week" and day.weekday() == s.weekday)
                or (s.every == "month" and day.day == s.monthday)):
            if tz is not None:
                candidate = datetime.combine(day, time(hour, minute), tzinfo=tz)
                # A time that doesn't exist that day (clocks forward) is taken as written; fold picks the first.
                candidate = candidate.astimezone(UTC).astimezone(tz)
            else:
                candidate = datetime.combine(day, time(hour, minute)).astimezone()
            if candidate > local_after:
                return candidate.astimezone().replace(tzinfo=None)
        day += timedelta(days=1)
    raise ValueError("No run found in the next 400 days")  # can't happen with the limits above
