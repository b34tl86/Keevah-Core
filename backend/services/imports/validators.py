"""The checks a department or staff row goes through: the same types the settings save uses, so both agree."""
from typing import Annotated

from pydantic import BeforeValidator, EmailStr, TypeAdapter, ValidationError

from backend.schemas.common import DepartmentKey, Extension, StaffName
from backend.schemas.tenant import _tidy_staff_email

_KEY = TypeAdapter(DepartmentKey)
_EXTENSION = TypeAdapter(Extension)
_NAME = TypeAdapter(StaffName)
_EMAIL = TypeAdapter(Annotated[EmailStr, BeforeValidator(_tidy_staff_email)])


def _checked(adapter: TypeAdapter, value: str) -> str | None:
    try:
        return adapter.validate_python(value)
    except ValidationError:
        return None


def department_key(value: str) -> str | None:
    return _checked(_KEY, value)


def extension(value: str) -> str | None:
    return _checked(_EXTENSION, value)


def staff_name(value: str) -> str | None:
    return _checked(_NAME, value)


def email(value: str) -> str | None:
    """The address as the settings save keeps it (validated, domain lower-cased), or None when it isn't one."""
    checked = _checked(_EMAIL, value)
    if checked is None:
        return None
    local, _, domain = checked.strip().rpartition("@")
    return f"{local}@{domain.lower()}"
