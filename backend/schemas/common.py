import re
import unicodedata
from datetime import datetime
from typing import Annotated

from pydantic import (
    AfterValidator,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
)

# Every request model: unknown fields rejected, no silent str→int/bool coercion.
STRICT_INPUT = ConfigDict(extra="forbid", strict=True)

# JSON can only carry datetimes and enums as strings, so these opt out of strict mode.
JsonDatetime = Annotated[datetime, Field(strict=False)]

# Extensions end up in Asterisk dialplan targets; digits only rules out injection.
Extension = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,15}$")]
DepartmentKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,49}$")]
STAFF_NAME_MAX = 50


def _plain_staff_name(value: str) -> str:
    """A person's name goes into the AI's instructions, so accept only a short plain name: it must start with a letter
    and hold only letters (any script, with their marks) and space . ' -  Mirrors telephony's _plain_name."""
    name = " ".join(value.split())
    if len(name) > STAFF_NAME_MAX:
        raise ValueError(f"Use up to {STAFF_NAME_MAX} characters.")
    if not name or not name[0].isalpha() or not all(
            ch.isalpha() or unicodedata.category(ch).startswith("M") or ch in " .'-" for ch in name):
        raise ValueError("Use letters for the name.")
    return name


StaffName = Annotated[str, AfterValidator(_plain_staff_name)]
Hostname = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9.\-:]{0,253}[A-Za-z0-9])?$")]
Subdomain = Annotated[str, StringConstraints(pattern=r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")]
Port = Annotated[int, Field(ge=1, le=65535)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]


def _blank_to_none(value):
    return None if isinstance(value, str) and not value.strip() else value


# HTML forms submit every field; an empty date/select/number means "not filtered", not "invalid".
Blankable = BeforeValidator(_blank_to_none)

_PHONE_SEPARATORS = re.compile(r"[\s\-.()]")
_PHONE = re.compile(r"^\+[1-9][0-9]{6,14}$")
PHONE_HINT = "Enter the number with its country code, like +971 50 123 4567"


def _normalise_phone(value: object) -> object:
    """"+971 50-123 4567" or "00971501234567" -> "+971501234567"; blank clears it. International format only:
    a local number is ambiguous across countries."""
    if not isinstance(value, str):
        return value
    digits = _PHONE_SEPARATORS.sub("", value.strip())
    if not digits:
        return None
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    if not _PHONE.match(digits):
        raise ValueError(PHONE_HINT)
    return digits


Phone = Annotated[str | None, BeforeValidator(_normalise_phone)]
# Sign-in names are compared lower-case, so every address is stored that way.
LowerEmail = Annotated[EmailStr, AfterValidator(lambda v: v.strip().lower())]
