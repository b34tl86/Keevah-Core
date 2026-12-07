"""Uploading departments: Name, Extension, Transfer (warm or cold) and Notes email.

Preview works out what each row would do and stores nothing. Apply works it out again from the same file and saves.
Uploads only add or update: a department is never removed, and an update keeps what the file doesn't say (a blank
Transfer or Notes email cell, and the department's other options).
"""
import re
from typing import Literal

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy.orm import Session

from backend.models import Tenant
from backend.schemas.tenant import department_options_problem
from backend.services import audit_service
from backend.services.scope import OrgScope

COLUMNS = ["Name", "Extension", "Transfer", "Notes email"]
MAX_DEPARTMENTS = 50

BAD_NAME = "Department names start with a letter and use letters, numbers and spaces, up to 50 characters."
BAD_EXTENSION = "Extensions are digits only."
BAD_TRANSFER = "Transfer is warm or cold."
BAD_EMAIL = "That isn't an email address."
TWICE = "Appears twice in this file."
OVER_LIMIT = f"Over the {MAX_DEPARTMENTS}-department limit."

_KEY = re.compile(r"[a-z][a-z0-9_]{0,49}")
_EXTENSION = re.compile(r"[0-9]{1,15}")
_EMAIL = TypeAdapter(EmailStr)
_DEFAULTS = {"transfer": "warm", "notes_email": None, "send_notes": "never"}


def normalise_department(name: str) -> str | None:
    """"Front Desk" -> "front_desk": trimmed, lower-cased, spaces and hyphens as "_". None when it still isn't a valid
    department name."""
    key = re.sub(r"[\s-]+", "_", (name or "").strip().lower())
    return key if _KEY.fullmatch(key) else None


def _address(value: str) -> str:
    local, _, domain = value.strip().rpartition("@")
    return f"{local}@{domain.lower()}"


def _option(tenant: Tenant, key: str) -> dict:
    return {**_DEFAULTS, **(tenant.department_options or {}).get(key, {})}


def _classify(tenant: Tenant, rows) -> list[dict]:
    """Each row with its status, reason and what Apply would save."""
    existing = dict(tenant.department_extensions or {})
    seen: set[str] = set()
    room = MAX_DEPARTMENTS - len(existing)
    out = []
    for line, cells in rows:
        values = {c: cells.get(c, "") for c in COLUMNS}
        entry = {"line": line, "status": "error", "reason": None, "values": values, "key": None, "extension": None,
                 "option": None}
        out.append(entry)
        key = normalise_department(values["Name"])
        extension = values["Extension"]
        transfer = values["Transfer"].lower()
        notes = values["Notes email"]
        if key is None:
            entry["reason"] = BAD_NAME
            continue
        if not _EXTENSION.fullmatch(extension):
            entry["reason"] = BAD_EXTENSION
            continue
        if transfer and transfer not in ("warm", "cold"):
            entry["reason"] = BAD_TRANSFER
            continue
        if notes:
            try:
                _EMAIL.validate_python(notes)
            except ValidationError:
                entry["reason"] = BAD_EMAIL
                continue
            notes = _address(notes)
        if key in seen:
            entry["reason"] = TWICE
            continue
        seen.add(key)

        is_new = key not in existing
        if is_new and room <= 0:
            entry["reason"] = OVER_LIMIT
            entry["over_limit"] = True
            continue
        before = _option(tenant, key)
        option = {**before, "transfer": transfer or before["transfer"], "notes_email": notes or before["notes_email"]}
        problem = department_options_problem({key: option}, {key: extension})
        if problem:
            entry["reason"] = problem
            continue
        entry["key"], entry["extension"], entry["option"] = key, extension, option
        if is_new:
            room -= 1
            entry["status"] = "new"
        else:
            changed = existing[key] != extension or option != before
            entry["status"] = "update" if changed else "same"
    return out


def preview(tenant: Tenant, rows) -> dict:
    entries = _classify(tenant, rows)
    counts = {s: sum(1 for e in entries if e["status"] == s) for s in ("new", "update", "same", "error")}
    return {
        "rows": [{"line": e["line"], "status": e["status"], "reason": e["reason"], "values": e["values"]}
                 for e in entries],
        "counts": counts,
        "over_limit": sum(1 for e in entries if e.get("over_limit")),
    }


def apply(db: Session, scope: OrgScope, rows, mode: Literal["add", "add_update"], file_name: str, request) -> dict:
    tenant = scope.tenant
    entries = _classify(tenant, rows)
    extensions = dict(tenant.department_extensions or {})
    options = {k: dict(v) for k, v in (tenant.department_options or {}).items()}
    added = updated = skipped = 0
    errors = []
    for e in entries:
        if e["status"] == "error":
            skipped += 1
            errors.append({"line": e["line"], "reason": e["reason"]})
        elif e["status"] == "update" and mode == "add":
            skipped += 1
        elif e["status"] in ("new", "update"):
            extensions[e["key"]] = e["extension"]
            if e["option"] != _DEFAULTS or e["key"] in options:
                options[e["key"]] = e["option"]
            if e["status"] == "new":
                added += 1
            else:
                updated += 1
    if added or updated:
        tenant.department_extensions = extensions
        tenant.department_options = options
    audit_service.record_in(db, scope, "import.departments", request=request, target_type="tenant",
                            target_id=tenant.id,
                            details={"file": file_name, "mode": mode, "added": added, "updated": updated,
                                     "skipped": skipped})
    db.commit()
    return {"added": added, "updated": updated, "skipped": skipped, "errors": errors}


def current_rows(tenant: Tenant) -> list[list[str]]:
    rows = []
    for key, extension in (tenant.department_extensions or {}).items():
        option = _option(tenant, key)
        rows.append([key, extension, option["transfer"], option["notes_email"] or ""])
    return rows
