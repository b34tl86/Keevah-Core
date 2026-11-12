"""Settings → Privacy → Caller data requests (issue #37): find, export and erase one caller's data, and stop
transcribing their calls.

callers.data_requests: Owners and Admins (and operators, naming the organisation); never a department-limited person,
since a caller's calls span every department. Requests are POSTs, so the number is never in a URL or a server log.
Every action is audited with a request id, who and when, and counts; never the number or the name, only a keyed hash
of the number (caller_ref) that matches up requests about the same caller.

Not legal advice: an organisation should check its process with its own counsel.
"""
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.orm import Session

from backend.dependencies import get_db, org_scope
from backend.middleware.rate_limit import limiter
from backend.models import Tenant
from backend.permissions import Cap
from backend.services import audit_service, caller_data
from backend.services.errors import field_error
from backend.services.phone_numbers import e164
from backend.services.scope import OrgScope

router = APIRouter(prefix="/api/tenants/{tenant_id}/caller-data", tags=["caller-data"])
REQUESTS = org_scope(Cap.CALLER_DATA, allow_platform=True)
SEARCH_LIMIT = "30/minute"
WRITE_LIMIT = "10/minute"
BAD_NUMBER = "Enter the caller's phone number, like 050 123 4567 or +44 7700 900123."
NOT_THE_NUMBER = "Type the same number again to confirm."
ON_A_CALL = "This caller is on a call right now. Try again when it has ended."
ALL_DEPARTMENTS = "Caller data requests cover every department, so they need access to all of them."

Number = Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)]


class SearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: Number | None = None
    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] | None = None


class NumberIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: Number


class EraseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: Number
    confirm: Number  # the number typed again
    opt_out: bool = False  # and don't record or transcribe it from now on


class OptOutIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: Number
    opted_out: bool


class Item(BaseModel):
    when: datetime | None
    title: str
    detail: str | None
    tags: list[str]
    link: str | None
    kept: str | None  # why Erase leaves it, for a person to remove by hand


class Source(BaseModel):
    key: str
    label: str
    count: int
    kept: int
    summary: str | None
    items: list[Item]


class CallerOut(BaseModel):
    numbers: list[str]
    on_call_now: bool
    opted_out: bool
    sources: list[Source]


class NameMatch(BaseModel):
    number: str
    names: list[str]
    calls: int
    last_call: datetime | None


class SearchOut(BaseModel):
    caller: CallerOut | None = None  # a number search
    matches: list[NameMatch] | None = None  # a name search: the numbers to pick from
    opt_outs: int  # numbers this organisation doesn't transcribe


class EraseOut(BaseModel):
    request_id: str
    erased: dict[str, int]
    kept: dict[str, int]
    opted_out: bool


def _tenant(scope: OrgScope) -> Tenant:
    if scope.departments is not None:  # effective_caps already takes the capability away; never rely on one place
        raise HTTPException(status.HTTP_403_FORBIDDEN, ALL_DEPARTMENTS)
    return scope.tenant


def _caller(db: Session, tenant: Tenant, number: str) -> caller_data.Caller:
    caller = caller_data.find_caller(db, tenant, number)
    if caller is None:
        raise field_error("number", BAD_NUMBER, 422)
    return caller


def _who(scope: OrgScope) -> str:
    return scope.user.full_name or scope.user.email


def _audit(db: Session, scope: OrgScope, request: Request, action: str, request_id: str, **details) -> None:
    audit_service.record_in(db, scope, action, request=request, target_type="tenant", target_id=scope.tenant_id,
                            details={"request_id": request_id, **details})


@router.post("/search", response_model=SearchOut)
@limiter.limit(SEARCH_LIMIT)
def search(body: SearchIn, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(REQUESTS)):
    """By number: everything about that caller. By name (no number): the numbers that gave it, to pick one."""
    tenant = _tenant(scope)
    rid = caller_data.request_id()
    opt_outs = caller_data.opt_out_count(db, tenant.id)
    if body.number:
        caller = _caller(db, tenant, body.number)
        found = caller_data.search(caller)
        _audit(db, scope, request, "caller_data.searched", rid, by="number", caller_ref=caller.ref,
               found=caller_data.counts(found))
        db.commit()
        return SearchOut(caller=CallerOut(**found), opt_outs=opt_outs)
    name = body.name or ""
    if len(name) < caller_data.NAME_MIN:
        raise field_error("name", "Enter a phone number, or at least two letters of a name.", 422)
    matches = caller_data.by_name(db, tenant, name)
    _audit(db, scope, request, "caller_data.searched", rid, by="name", found={"numbers": len(matches)})
    db.commit()
    return SearchOut(matches=[NameMatch(**m) for m in matches], opt_outs=opt_outs)


@router.post("/export")
@limiter.limit(WRITE_LIMIT)
def export(body: NumberIn, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(REQUESTS)):
    """Everything about the caller as a JSON file: calls with their transcripts, summaries and messages, contacts and
    calls not saved yet."""
    tenant = _tenant(scope)
    caller = _caller(db, tenant, body.number)
    rid = caller_data.request_id()
    data = caller_data.export(caller, rid)
    exported = {k: len(v) for k, v in data.items() if isinstance(v, list) and k != "numbers"}
    _audit(db, scope, request, "caller_data.exported", rid, caller_ref=caller.ref, exported=exported)
    db.commit()
    return JSONResponse(jsonable_encoder(data), headers={
        "Content-Disposition": f'attachment; filename="caller-data-{rid}.json"', "Cache-Control": "no-store"})


@router.post("/erase", response_model=EraseOut)
@limiter.limit(WRITE_LIMIT)
def erase(body: EraseIn, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(REQUESTS)):
    """Erase everything about the caller, once the number has been typed twice. What the organisation itself decided
    (contacts its staff added, its block lists) stays, and the answer says how many."""
    tenant = _tenant(scope)
    caller = _caller(db, tenant, body.number)
    if e164(body.confirm, tenant.country_code) != caller.number:
        raise field_error("confirm", NOT_THE_NUMBER, 422)
    rid = caller_data.request_id()
    kept = {s["key"]: s["kept"] for s in caller_data.search(caller)["sources"] if s["kept"]}
    try:
        erased = caller_data.erase(caller)
    except caller_data.CallInProgress:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, ON_A_CALL) from None
    opted_out = body.opt_out and caller_data.set_opt_out(caller, True, _who(scope))
    _audit(db, scope, request, "caller_data.erased", rid, caller_ref=caller.ref, erased=erased, kept=kept)
    if opted_out:
        _audit(db, scope, request, "caller_data.opt_out_added", rid, caller_ref=caller.ref)
    db.commit()
    for step in caller.after_commit:
        step()
    return EraseOut(request_id=rid, erased=erased, kept=kept,
                    opted_out=body.opt_out or caller_data.is_opted_out(db, tenant.id, caller.number))


@router.put("/opt-out", response_model=CallerOut)
@limiter.limit(WRITE_LIMIT)
def opt_out(body: OptOutIn, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(REQUESTS)):
    """Don't record or transcribe this number (and any merged into its contact) from now on, or do again."""
    tenant = _tenant(scope)
    caller = _caller(db, tenant, body.number)
    if caller_data.set_opt_out(caller, body.opted_out, _who(scope)):
        action = "caller_data.opt_out_added" if body.opted_out else "caller_data.opt_out_removed"
        _audit(db, scope, request, action, caller_data.request_id(), caller_ref=caller.ref)
    db.commit()
    return CallerOut(**caller_data.search(caller))
