"""Uploading the staff directory: Name, Extension, Department, Email and Send notes (never, always or ask: their call
notes, #74). The PIN is never part of it.

Preview works out what each row would do and stores nothing. Apply works it out again from the same file and saves.
Uploads only add or update: nobody is removed, and an update keeps what the file doesn't say (a blank Department or
Email or Send notes cell) and the name as it is stored, which a PIN is tied to.
"""
from typing import Literal

from sqlalchemy.orm import Session

from backend.models import Tenant
from backend.schemas.tenant import STAFF_MAX, staff_notes_problem
from backend.services import audit_service, transfer_notes
from backend.services.imports import validators
from backend.services.imports.departments import normalise_department
from backend.services.scope import OrgScope

COLUMNS = ["Name", "Extension", "Department", "Email", "Send notes"]

BAD_NAME = "Names start with a letter and use letters, spaces, . ' and -, up to 50 characters."
BAD_EXTENSION = "Extensions are digits only."
BAD_EMAIL = "That isn't an email address."
BAD_SEND_NOTES = "Send notes is never, always or ask."
TWICE = "Appears twice in this file."
OVER_LIMIT = f"Over the {STAFF_MAX}-person limit."


def _same_name(name: str) -> str:
    return " ".join(name.split()).casefold()


def _classify(tenant: Tenant, rows) -> list[dict]:
    """Each row with its status, reason and what Apply would save."""
    departments = tenant.department_extensions or {}
    existing = {_same_name(p["name"]): p for p in tenant.staff_directory or []}
    emails = {p["email"].casefold(): p["name"] for p in existing.values() if p.get("email")}
    seen: set[str] = set()
    room = STAFF_MAX - len(existing)
    out = []
    for line, cells in rows:
        values = {c: cells.get(c, "") for c in COLUMNS}
        entry = {"line": line, "status": "error", "reason": None, "values": values, "person": None}
        out.append(entry)
        name = validators.staff_name(values["Name"])
        if name is None:
            entry["reason"] = BAD_NAME
            continue
        extension = values["Extension"]
        if validators.extension(extension) is None:
            entry["reason"] = BAD_EXTENSION
            continue
        department = values["Department"].strip()
        key = None
        if department:
            key = normalise_department(department)
            if key is None or key not in departments:
                entry["reason"] = f"There's no department called {department}."
                continue
        email = values["Email"].strip()
        if email:
            email = validators.email(email)
            if email is None:
                entry["reason"] = BAD_EMAIL
                continue
        send_notes = values["Send notes"].strip().lower()
        if send_notes and send_notes not in transfer_notes.MODES:
            entry["reason"] = BAD_SEND_NOTES
            continue
        same = _same_name(name)
        if same in seen:
            entry["reason"] = TWICE
            continue
        seen.add(same)
        before = existing.get(same)
        other = emails.get(email.casefold()) if email else None
        if other is not None and (before is None or other != before["name"]):
            entry["reason"] = f"{email} is already used by {other}."
            continue
        if before is None and room <= 0:
            entry["reason"] = OVER_LIMIT
            entry["over_limit"] = True
            continue
        if before is None:
            person = {"name": name, "extension": extension, "department": key, "email": email or None,
                      "send_notes": send_notes or "never"}
        else:
            person = {"name": before["name"], "extension": extension, "department": key or before.get("department"),
                      "email": email or before.get("email"),
                      "send_notes": send_notes or transfer_notes.mode(before.get("send_notes"))}
        if problem := staff_notes_problem([person], tenant.department_options or {}):
            entry["reason"] = problem
            continue
        if before is None:
            room -= 1
            entry["status"] = "new"
        else:
            changed = any(person[f] != before.get(f) for f in ("extension", "department", "email")) or \
                person["send_notes"] != transfer_notes.mode(before.get("send_notes"))
            entry["status"] = "update" if changed else "same"
        if person["email"]:
            emails[person["email"].casefold()] = person["name"]
        entry["person"] = person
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
    staff = [dict(p) for p in tenant.staff_directory or []]
    where = {_same_name(p["name"]): i for i, p in enumerate(staff)}
    added = updated = skipped = 0
    errors = []
    for e in entries:
        if e["status"] == "error":
            skipped += 1
            errors.append({"line": e["line"], "reason": e["reason"]})
        elif e["status"] == "update" and mode == "add":
            skipped += 1
        elif e["status"] == "new":
            staff.append(e["person"])
            added += 1
        elif e["status"] == "update":
            staff[where[_same_name(e["person"]["name"])]] = e["person"]
            updated += 1
    if added or updated:
        before = {_same_name(p["name"]): transfer_notes.mode(p.get("send_notes")) for p in tenant.staff_directory or []}
        tenant.staff_directory = staff
        moved = {m["person"]: m["department"] for m in transfer_notes.adopt(tenant)}  # an unsorted address, now theirs
        for person in tenant.staff_directory:
            was, now = before.get(_same_name(person["name"]), "never"), transfer_notes.mode(person.get("send_notes"))
            if was != now:
                details = {"person": person["name"], "from": was, "to": now}
                if person["name"] in moved:
                    details["note"] = f"moved from the {moved[person['name']]} department"
                audit_service.record_in(db, scope, "staff.send_notes_changed", request=request, target_type="tenant",
                                        target_id=tenant.id, details=details)
    audit_service.record_in(db, scope, "import.staff", request=request, target_type="tenant", target_id=tenant.id,
                            details={"file": file_name, "mode": mode, "added": added, "updated": updated,
                                     "skipped": skipped})
    db.commit()
    return {"added": added, "updated": updated, "skipped": skipped, "errors": errors}


def current_rows(tenant: Tenant) -> list[list[str]]:
    return [[p["name"], p["extension"], p.get("department") or "", p.get("email") or "",
             transfer_notes.mode(p.get("send_notes"))]
            for p in tenant.staff_directory or []]
