"""Contacts as a CSV file (#68): the export, and the import that checks each row as the API checks a contact.

Columns: name, number, company, email, job_title, notes, say_as, kept (yes/no), then one column per label of the
contact's other numbers (mobile, office, home, other), each holding that label's numbers joined by "; ". An empty cell
on import leaves that field as it is; a row whose number is one of an existing contact's numbers updates that contact.
"""
import csv
import io
from dataclasses import dataclass, field
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy.orm import Session

from backend.models import Contact
from backend.models.contact import SOURCE_ADMIN
from backend.services import contacts
from backend.services.phone_numbers import e164 as to_e164

COLUMNS = ["name", "number", "company", "email", "job_title", "notes", "say_as", "kept", "mobile", "office", "home",
           "other"]
LABELS = ("mobile", "office", "home", "other")
TEXT = ("name", "company", "email", "job_title", "notes", "say_as")
MAX_BYTES = 1_048_576
MAX_ROWS = 1000
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
YES, NO = {"yes", "y", "true", "1"}, {"no", "n", "false", "0"}
BAD_KEPT = "Use yes or no."
NOT_UTF8 = "This file isn't UTF-8. Save it as CSV (UTF-8) and try again."
NO_HEADER = "The first row must have name and number columns."


class BadFile(ValueError):
    """The file can't be read as a contacts CSV at all (the route answers 422 under `file`)."""


@dataclass
class ImportResult:
    added: int = 0
    updated: int = 0
    problems: list[dict] = field(default_factory=list)


def _out(value: str | None) -> str:
    value = value or ""  # a cell a spreadsheet would run as a formula is written as text
    return "'" + value if value.startswith(FORMULA_START) else value


def _in(value: str | None) -> str:
    value = (value or "").strip()
    return value[1:] if value.startswith("'") and value[1:].startswith(FORMULA_START) else value


def write(items: list[Contact]) -> str:
    out = io.StringIO()
    out.write("\ufeff")  # a byte-order mark, so Excel reads Arabic and accented names as UTF-8
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    for c in items:
        by_label = {label: [] for label in LABELS}
        for number in c.other_numbers or []:
            by_label[(c.number_labels or {}).get(number, "other")].append(number)
        writer.writerow([_out(c.name), _out(c.number), *(_out(getattr(c, f)) for f in TEXT[1:]), "yes" if c.kept else "no",
                         *(_out("; ".join(by_label[label])) for label in LABELS)])
    return out.getvalue()


def _rows(data: bytes) -> list[tuple[int, dict[str, str]]]:
    if len(data) > MAX_BYTES:
        raise BadFile("The file is over 1 MB.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise BadFile(NOT_UTF8) from None
    reader = csv.reader(io.StringIO(text))
    try:
        header = [h.strip().lower() for h in next(reader, [])]
        if "name" not in header or "number" not in header:
            raise BadFile(NO_HEADER)
        rows = []
        for n, cells in enumerate(reader, start=2):
            if any(c.strip() for c in cells):
                rows.append((n, {h: _in(cells[i]) if i < len(cells) else "" for i, h in enumerate(header)}))
    except csv.Error:
        raise BadFile("This file isn't a CSV.") from None
    if len(rows) > MAX_ROWS:
        raise BadFile(f"Up to {MAX_ROWS:,} rows a file.")
    return rows


def _payload(row: dict[str, str]) -> tuple[SimpleNamespace, str | None]:
    """The row as the API's ContactIn: a detail left empty isn't set, so an update leaves it alone."""
    values = {f: row.get(f) or None for f in TEXT[1:]}
    given = [(label, part.strip()) for label in LABELS for part in (row.get(label) or "").split(";") if part.strip()]
    kept = (row.get("kept") or "").lower()
    problem = BAD_KEPT if kept and kept not in YES | NO else None
    others = [SimpleNamespace(number=n, label=label) for label, n in given] if given else None
    fields_set = {f for f, v in values.items() if v} | ({"other_numbers"} if given else set())
    return SimpleNamespace(**values, other_numbers=others, kept=None if not kept else kept in YES,
                           model_fields_set=fields_set), problem


def _problem(row: int, exc: HTTPException) -> dict:
    first = exc.detail[0] if isinstance(exc.detail, list) else {"loc": ["body", "number"], "msg": str(exc.detail)}
    return {"row": row, "field": first["loc"][-1], "message": first["msg"]}


def _existing(db: Session, tenant_id: int, number: str) -> Contact | None:
    e164 = contacts.uae_number(number) or to_e164(number)
    return contacts.by_number(db, tenant_id, e164) if e164 else None


def read(db: Session, tenant_id: int, data: bytes, actor: str) -> ImportResult:
    """Save the good rows in one transaction, and say what was wrong with the others. Raises BadFile for a file that
    isn't a contacts CSV."""
    result = ImportResult()
    total = contacts.count(db, tenant_id)
    for n, row in _rows(data):
        payload, bad_kept = _payload(row)
        if bad_kept:
            result.problems.append({"row": n, "field": "kept", "message": bad_kept})
            continue
        editing = _existing(db, tenant_id, row.get("number", ""))
        try:
            if editing is None and total >= contacts.MAX_CONTACTS:
                raise HTTPException(422, [{"loc": ["body", "number"], "msg": contacts.TOO_MANY}])
            # A row naming one of its other numbers keeps the contact's own main number.
            number = editing.number if editing is not None and row["number"] != editing.number and (
                to_e164(row["number"]) in (editing.other_numbers or [])) else row["number"]
            name, number = contacts.checked(db, tenant_id, row.get("name") or (editing.name if editing else ""),
                                            number, editing=editing)
            details = contacts.checked_details(db, tenant_id, payload, editing=editing, number=number)
        except HTTPException as exc:
            result.problems.append(_problem(n, exc))
            continue
        if editing is None:
            db.add(Contact(tenant_id=tenant_id, name=name, number=number, created_by=actor, source=SOURCE_ADMIN,
                           kept=payload.kept is not False, **details))
            result.added += 1
            total += 1
        else:
            editing.name, editing.number = name, number
            for key, value in details.items():
                setattr(editing, key, value)
            if payload.kept is not None:
                editing.kept = payload.kept
            if editing.suggested_name and editing.suggested_name.lower() == name.lower():
                editing.suggested_name = None
            if editing.suggested_say_as and editing.suggested_say_as.lower() == (editing.say_as or "").lower():
                editing.suggested_say_as = None
            result.updated += 1
        db.flush()  # the next row is checked against this one
    db.commit()
    return result
