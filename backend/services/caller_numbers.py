"""Every call's caller number in one standard form (E.164), so reports can group and match callers.

New calls get it when they're saved (call_facts.fill_report_fields). Calls from before it, and every call again after
an organisation changes its country code, get it from a timed job in batches: each batch commits with its cursor, so
a restart carries on where it stopped, and the index is built only once every row is filled.
"""
import time
from collections.abc import Sequence
from datetime import timedelta

from sqlalchemy import bindparam, func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import CallLog, SystemSetting, Tenant
from backend.services.phone_numbers import e164

STATE_KEY = "caller_numbers_backfill"  # {"after_id": int, "done": bool, "generation": int}; missing: not started
BATCH = 500
JOB_EVERY = timedelta(minutes=1)
INDEX = "ix_call_logs_tenant_caller_e164"

_calls = CallLog.__table__
_settings = SystemSetting.__table__


def normalise(caller_id: str | None, country_code: str | None) -> str | None:
    """The caller's number as E.164 with the organisation's country code: the one form every report groups and
    matches on. None for a withheld number, an extension or anything else that isn't a phone number."""
    return e164(caller_id, country_code)


def normalise_list(numbers: Sequence[str], country_code: str | None) -> list[str]:
    """A typed or pasted list as the numbers it holds: each normalised, those that aren't numbers dropped, and each
    number once, in the order first given."""
    found = (normalise(n, country_code) for n in numbers)
    return list(dict.fromkeys(n for n in found if n is not None))


def _state(db: Session) -> dict | None:
    return db.scalar(select(_settings.c.value).where(_settings.c.key == STATE_KEY))


def _save(db: Session, generation: int, after_id: int, done: bool) -> bool:
    """Move the cursor, unless a restart() changed the generation since this batch read it."""
    result = db.execute(update(_settings).where(
        _settings.c.key == STATE_KEY, func.json_extract(_settings.c.value, "$.generation") == generation,
    ).values(value={"after_id": after_id, "done": done, "generation": generation}, updated_at=utcnow()))
    return result.rowcount == 1


def backfill_batch(db: Session, limit: int = BATCH) -> bool:
    """Fill the next `limit` calls' numbers and commit them with the cursor. Returns True once every call is filled.

    Only the id, the caller ID and the organisation's country code are read, so nothing is decrypted.
    """
    state = _state(db)
    if state is None:  # committed first, so a restart() from another session updates it rather than racing it
        db.execute(insert(_settings).values(key=STATE_KEY, value={"after_id": 0, "done": False, "generation": 0},
                                            updated_at=utcnow()).on_conflict_do_nothing(index_elements=["key"]))
        db.commit()
        state = _state(db)
    if state.get("done"):
        return True
    generation, after_id = state.get("generation", 0), state.get("after_id", 0)
    rows = db.execute(select(CallLog.id, CallLog.caller_id, Tenant.country_code)
                      .join(Tenant, Tenant.id == CallLog.tenant_id)
                      .where(CallLog.id > after_id).order_by(CallLog.id).limit(limit)).all()
    if not rows:
        next(i for i in _calls.indexes if i.name == INDEX).create(db.connection(), checkfirst=True)
        if not _save(db, generation, after_id, True):
            db.rollback()
            return False
        db.commit()
        return True
    values = [{"b_id": call_id, "b_e164": normalise(caller_id, country_code)}
              for call_id, caller_id, country_code in rows]
    # Core, by id: a call erased between the read and this write is simply not there to update.
    db.execute(update(_calls).where(_calls.c.id == bindparam("b_id")).values(caller_e164=bindparam("b_e164")), values)
    if not _save(db, generation, rows[-1].id, False):
        db.rollback()  # a country-code change committed meanwhile: these numbers may be in the old code
        return False
    db.commit()
    return False


def ready(db: Session) -> bool:
    """Every call's number is filled (and in its organisation's current country code)."""
    state = _state(db)
    return bool(state and state.get("done"))


def restart(db: Session) -> None:
    """Fill every call's number again, from the first call: an organisation's country code changed. Doesn't commit,
    so it lands with the change; a batch being worked out meanwhile then rolls back."""
    fresh = {"after_id": 0, "done": False, "generation": 1}
    stmt = insert(_settings).values(key=STATE_KEY, value=fresh, updated_at=utcnow())
    db.execute(stmt.on_conflict_do_update(index_elements=["key"], set_={
        "value": func.json_object("after_id", 0, "done", func.json("false"), "generation",
                                  func.coalesce(func.json_extract(_settings.c.value, "$.generation"), 0) + 1),
        "updated_at": utcnow()}))


def run(session_factory, budget_seconds: float = 10.0) -> bool:
    """The timed job: batches until every call is filled or the budget is spent. Returns True once finished."""
    deadline = time.monotonic() + budget_seconds
    with session_factory() as db:
        while True:
            finished = backfill_batch(db)
            if finished or time.monotonic() >= deadline:
                return finished
