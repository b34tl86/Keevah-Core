"""Who gets a call's notes after a transfer (#74).

Notes go to people, not departments. Each person on the staff directory has Send notes: "never" (the default),
"always", or "ask" (the colleague who answers is asked; never on a cold transfer). "always" and "ask" need the person's
own email on the staff directory.

- A caller who asked for a person: the notes go to that person, at their own address.
- A caller put through to a department: the notes go to everyone in it set to "always", and to everyone set to "ask"
  when whoever answered said yes.

Departments used to hold one notes address each. The upgrade (backfill) moves a department's setting to the person
whose staff-directory email is that address. An address that matches nobody keeps getting the department's notes, as
before, until an admin sorts it out (Settings → Departments lists them): either by giving someone on the staff
directory that address, which moves it to them on the next save (adopt), or by stopping it. Its notes also go to a
named person in that department whose own Send notes is "never", so nobody's notes stop during the update.

A stored department option keeps those two keys ("notes_email", "send_notes") only while its address is unsorted;
the API never writes them any more.
"""
import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import SystemSetting, Tenant
from backend.services import audit_service

log = logging.getLogger(__name__)

MODES = ("never", "always", "ask")
LEGACY_KEYS = ("notes_email", "send_notes")
FLAG = "transfer_notes_to_people_v1"


def mode(value: object) -> str:
    """A Send notes value as it acts: anything the API never writes reads "never"."""
    return value if isinstance(value, str) and value in MODES else "never"


def person_key(name: object) -> str:
    """A name as the staff list compares names: spaces collapsed, any case."""
    return " ".join(name.split()).casefold() if isinstance(name, str) else ""


def _people(tenant: Tenant) -> list[dict]:
    return [p for p in tenant.staff_directory or [] if isinstance(p, dict) and isinstance(p.get("name"), str)]


def find_person(tenant: Tenant, name: str | None) -> dict | None:
    key = person_key(name)
    return next((p for p in _people(tenant) if person_key(p["name"]) == key), None) if key else None


def legacy(tenant: Tenant, department: str | None) -> tuple[str, str] | None:
    """(address, mode) a department still sends its notes to from before #74, or None."""
    option = (tenant.department_options or {}).get(department) if department else None
    if not isinstance(option, dict):
        return None
    address = option.get("notes_email")
    if not isinstance(address, str) or not address.strip() or mode(option.get("send_notes")) == "never":
        return None
    return address.strip(), mode(option.get("send_notes"))


def unsorted(tenant: Tenant) -> list[dict]:
    """The departments whose notes address from before #74 matches nobody on the staff directory, for admins to sort
    out: [{"department", "email", "send_notes"}], by department."""
    out = []
    for department in sorted(tenant.department_options or {}):
        option = (tenant.department_options or {}).get(department)
        if isinstance(option, dict) and isinstance(option.get("notes_email"), str) and option["notes_email"].strip():
            out.append({"department": department, "email": option["notes_email"].strip(),
                        "send_notes": mode(option.get("send_notes"))})
    return out


def without_legacy(option: dict) -> dict:
    return {k: v for k, v in option.items() if k not in LEGACY_KEYS}


def keep_legacy(new_options: dict, stored: dict | None) -> dict:
    """Department options saved from the dashboard, with each department's unsorted address kept as it was stored (the
    API can't write it, so a save never drops it by accident). A department that is gone takes it with it."""
    out = {}
    for name, option in new_options.items():
        kept = {k: v for k, v in ((stored or {}).get(name) or {}).items() if k in LEGACY_KEYS}
        out[name] = {**without_legacy(dict(option)), **kept}
    return out


def adopt(tenant: Tenant) -> list[dict]:
    """Move each unsorted department address to the person on the staff directory whose email it is: they get the
    department's Send notes if theirs is "never" (a choice of their own wins), and the department stops sending to
    it. Changes the tenant in place; returns what moved, [{"department", "person", "send_notes"}]. A cold department's
    "ask" can't move (it was never possible), so it moves as "always"."""
    moved = []
    options = dict(tenant.department_options or {})
    staff = [dict(p) for p in tenant.staff_directory or []]
    for row in unsorted(tenant):
        address = row["email"].casefold()
        index = next((i for i, p in enumerate(staff) if isinstance(p, dict)
                      and isinstance(p.get("email"), str) and p["email"].strip().casefold() == address), None)
        if index is None:
            continue
        person = staff[index]
        wanted = row["send_notes"]
        if wanted == "ask" and _cold(tenant, person.get("department"), options):
            wanted = "always"
        if mode(person.get("send_notes")) == "never" and wanted != "never":
            person["send_notes"] = wanted
        options[row["department"]] = without_legacy(dict(options[row["department"]]))
        moved.append({"department": row["department"], "person": person["name"],
                      "send_notes": mode(person.get("send_notes"))})
    if moved:
        tenant.department_options = options
        tenant.staff_directory = staff
    return moved


def stop(tenant: Tenant, departments: list[str]) -> list[str]:
    """Stop the unsorted addresses of these departments; returns the departments that had one."""
    options = dict(tenant.department_options or {})
    stopped = []
    for name in departments:
        option = options.get(name)
        if isinstance(option, dict) and any(k in option for k in LEGACY_KEYS):
            options[name] = without_legacy(option)
            stopped.append(name)
    if stopped:
        tenant.department_options = options
    return stopped


def _cold(tenant: Tenant, department: str | None, options: dict | None = None) -> bool:
    option = (options if options is not None else tenant.department_options or {}).get(department) if department \
        else None
    return isinstance(option, dict) and option.get("transfer") == "cold"


def backfill(db: Session) -> None:
    """Once, at the first start after the update: adopt() for every organisation, audited with no actor."""
    if db.get(SystemSetting, FLAG) is not None:
        return
    try:
        total = 0
        for tenant in db.scalars(select(Tenant).order_by(Tenant.id)):
            for row in adopt(tenant):
                audit_service.record(db, "staff.send_notes_changed", tenant_id=tenant.id, target_type="tenant",
                                     target_id=tenant.id,
                                     details={"person": row["person"], "send_notes": row["send_notes"],
                                              "note": f"upgrade: moved from the {row['department']} department"})
                total += 1
        db.add(SystemSetting(key=FLAG, value={"done": True}))
        db.commit()
    except BaseException:
        db.rollback()
        raise
    if total:
        log.info("Moved %d department notes addresses to people on the staff directory", total)


# ------------------------------------------------------------ what the telephony service is told


def telephony_person_mode(tenant: Tenant, person: dict) -> str:
    """A person's Send notes as a call uses it: their own, or, while it is "never", their department's unsorted
    address's (whose notes they then go to)."""
    own = mode(person.get("send_notes"))
    if own != "never":
        return own
    found = legacy(tenant, person.get("department"))
    return found[1] if found else "never"


def telephony_department(tenant: Tenant, department: str) -> dict:
    """{"send_notes", "ask_notes"} for a transfer to a department: "always" when anyone in it (or its unsorted address)
    is "always", else "ask" when anyone is "ask"; ask_notes when anyone is "ask", so a department with both still asks
    whoever answers. A cold department never asks."""
    modes = {mode(p.get("send_notes")) for p in _people(tenant) if p.get("department") == department
             and isinstance(p.get("email"), str) and p["email"].strip()}
    if found := legacy(tenant, department):
        modes.add(found[1])
    ask = "ask" in modes and not _cold(tenant, department)
    send = "always" if "always" in modes else "ask" if ask else "never"
    return {"send_notes": send, "ask_notes": ask}


# ------------------------------------------------------------ who a call's notes go to


@dataclass
class Recipient:
    named: str  # the subject's "for …": the person asked for, or the department as the dashboard shows it
    department: str | None
    person: dict | None = None  # someone on the staff directory, checked against the share setting before sending
    address: str | None = None  # an unsorted department address, sent as before #74


def recipients(tenant: Tenant, department: str | None, person: str | None, yes: bool) -> tuple[list[Recipient],
                                                                                               str | None]:
    """Who one transfer's notes go to now (settings are read when the notes go, not when the call was made), and why
    nobody does when nobody should but someone was expected (a person with no email): (recipients, problem)."""
    said = (department or "").replace("_", " ")  # "customer service"
    if person:
        entry = find_person(tenant, person)
        own = mode(entry.get("send_notes")) if entry else "never"
        if entry is not None and own != "never":
            if own == "ask" and not yes:
                return [], None
            if not (isinstance(entry.get("email"), str) and entry["email"].strip()):
                return [], NO_PERSON_ADDRESS
            return [Recipient(entry["name"], department, person=entry)], None
        department = entry.get("department") if entry else department
        found = legacy(tenant, department)
        if found and (found[1] == "always" or yes):
            return [Recipient(person, department, address=found[0])], None
        return [], None
    if not department:
        return [], None
    out = [Recipient(said, department, person=p) for p in _people(tenant) if p.get("department") == department
           and isinstance(p.get("email"), str) and p["email"].strip()
           and (mode(p.get("send_notes")) == "always" or (mode(p.get("send_notes")) == "ask" and yes))]
    found = legacy(tenant, department)
    if found and (found[1] == "always" or yes):
        out.append(Recipient(said, department, address=found[0]))
    if not out and department not in (tenant.department_extensions or {}):
        return [], NO_DEPARTMENT
    return out, None


NO_PERSON_ADDRESS = "Notes not sent: the person has no email address in the staff directory"
NO_DEPARTMENT = "Notes not sent: the department no longer exists"
NOT_ALLOWED = ("Notes not sent: who calls can be emailed to (Settings → Staff directory) doesn't allow this person's "
               "address")
