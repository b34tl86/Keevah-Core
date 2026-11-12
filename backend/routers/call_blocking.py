"""Spam and robocall blocking (issue #35): Settings → Blocked numbers, Block this number on a call, and the platform's
blocklist.

The lists (block and allow) need calls.block: Owners, Admins, Managers and Receptionists, who see the spam first.
What a blocked caller gets, and auto-block, is what callers hear, so it needs settings.reception (Owners and Admins).
The platform-wide blocklist is for operators. Every change is audited.
"""
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.orm import Session

from backend.dependencies import get_db, org_scope, platform_operator
from backend.middleware.rate_limit import limiter
from backend.models import Tenant, User
from backend.permissions import Cap
from backend.services import ai_models, ai_notice, audit_service, call_blocking
from backend.services.call_service import get_call_log
from backend.services.errors import field_error
from backend.services.scope import OrgScope

router = APIRouter(tags=["call-blocking"])
LISTS = org_scope(Cap.CALLS_BLOCK, allow_platform=True)
WRITE_LIMIT = "30/minute"
ENTRY_NOT_FOUND = "That number isn't on the list any more"


class EntryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: Annotated[str, StringConstraints(max_length=40)]
    list: Literal["block", "allow"] = "block"
    kind: Literal["number", "prefix"] = "number"
    note: Annotated[str, StringConstraints(max_length=200)] | None = None


class BlockCallIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: Annotated[str, StringConstraints(max_length=200)] | None = None


class EntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    list: str
    kind: str
    number: str
    note: str | None
    source: str
    created_at: datetime
    created_by: str | None
    blocked_calls: int
    last_blocked_at: datetime | None

    @classmethod
    def of(cls, entry) -> "EntryOut":
        return cls(id=entry.id, list=entry.list, kind=entry.kind, number=entry.label, note=entry.note,
                   source=entry.source, created_at=entry.created_at, created_by=entry.created_by,
                   blocked_calls=entry.blocked_calls or 0, last_blocked_at=entry.last_blocked_at)


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["hang_up", "message", "fallback"]
    message: Annotated[str, StringConstraints(max_length=300)] | None = None
    auto_block: bool = False


class SettingsOut(BaseModel):
    action: str
    message: str | None
    default_message: str
    auto_block: bool
    has_fallback: bool  # the organisation has a fallback extension to send blocked callers to


class BlockingOut(BaseModel):
    entries: list[EntryOut]
    settings: SettingsOut
    platform_entries: int  # numbers the platform's blocklist blocks for every organisation


class PlatformOut(BaseModel):
    entries: list[EntryOut]


def _who(user: User) -> str:
    return user.full_name or user.email


def _settings_out(tenant: Tenant) -> SettingsOut:
    s = call_blocking.settings_of(tenant)
    return SettingsOut(action=s.action, message=s.message, default_message=call_blocking.DEFAULT_MESSAGE,
                       auto_block=s.auto_block, has_fallback=bool((tenant.ai_fallback_extension or "").strip()))


def _tenant(scope: OrgScope) -> Tenant:
    if scope.tenant is None:  # an operator who named no organisation
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose an organisation.")
    return scope.tenant


@router.get("/api/tenants/{tenant_id}/call-blocking", response_model=BlockingOut)
def read_blocking(db: Session = Depends(get_db), scope: OrgScope = Depends(LISTS)):
    tenant = _tenant(scope)
    return BlockingOut(entries=[EntryOut.of(e) for e in call_blocking.listed(db, tenant.id)],
                       settings=_settings_out(tenant), platform_entries=call_blocking.count(db, None))


@router.post("/api/tenants/{tenant_id}/call-blocking/entries", response_model=EntryOut,
             status_code=status.HTTP_201_CREATED)
@limiter.limit(WRITE_LIMIT)
def add_entry(body: EntryIn, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(LISTS)):
    tenant = _tenant(scope)
    entry = call_blocking.add(db, tenant, list_name=body.list, kind=body.kind, number=body.number, note=body.note,
                              source="manual", created_by=_who(scope.user))
    audit_service.record_in(db, scope, "call_block.added", request=request, target_type="tenant",
                            target_id=tenant.id, details=call_blocking.describe(entry))
    db.commit()
    return EntryOut.of(entry)


@router.delete("/api/tenants/{tenant_id}/call-blocking/entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit(WRITE_LIMIT)
def remove_entry(entry_id: int, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(LISTS)):
    tenant = _tenant(scope)
    entry = call_blocking.find(db, tenant.id, entry_id)
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, ENTRY_NOT_FOUND)
    audit_service.record_in(db, scope, "call_block.removed", request=request, target_type="tenant",
                            target_id=tenant.id, details=call_blocking.describe(entry))
    db.delete(entry)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/api/tenants/{tenant_id}/call-blocking/settings", response_model=SettingsOut)
@limiter.limit(WRITE_LIMIT)
def save_settings(body: SettingsIn, request: Request, background: BackgroundTasks, db: Session = Depends(get_db),
                  scope: OrgScope = Depends(org_scope(Cap.SETTINGS_RECEPTION, allow_platform=True))):
    tenant = _tenant(scope)
    typed = (body.message or "").strip()
    if typed and (problem := call_blocking.message_problem(typed)):
        raise field_error("message", problem, 422)
    message = " ".join(typed.split()) or None
    before = call_blocking.settings_of(tenant)
    after = call_blocking.BlockSettings(body.action, message, body.auto_block)
    if after != before:
        tenant.call_blocking = after.stored()
        audit_service.record_in(db, scope, "call_block.settings_changed", request=request, target_type="tenant",
                                target_id=tenant.id, details={"before": before.stored(), "after": after.stored()})
    db.commit()
    notice = call_blocking.message_notice(tenant, ai_models.get_models(db).live_model)
    if notice is not None and not ai_notice.audio_ready(notice.key):
        background.add_task(ai_notice.ensure_audio, notice.text, notice.voice, notice.model)
    return _settings_out(tenant)


@router.post("/api/call-logs/{call_id}/block", response_model=EntryOut, status_code=status.HTTP_201_CREATED)
@limiter.limit(WRITE_LIMIT)
def block_caller(call_id: int, request: Request, body: BlockCallIn | None = None, db: Session = Depends(get_db),
                 scope: OrgScope = Depends(LISTS)):
    """Block this number: the caller of a call the person can see goes on its organisation's blocklist."""
    call = get_call_log(db, scope, call_id)
    tenant = db.get(Tenant, call.tenant_id)
    if not call_blocking.number_key(call.caller_id):
        raise HTTPException(status.HTTP_409_CONFLICT, call_blocking.NO_NUMBER)
    entry = call_blocking.add(db, tenant, list_name=call_blocking.BLOCK, kind=call_blocking.NUMBER,
                              number=_as_typed(call.caller_id), note=body.note if body else None, source="call",
                              created_by=_who(scope.user))
    audit_service.record(db, "call_block.added", actor=scope.user, actor_role=scope.actor_role, request=request,
                         tenant_id=tenant.id, target_type="call", target_id=call.id,
                         details={**call_blocking.describe(entry), "call_id": call.id})
    db.commit()
    return EntryOut.of(entry)


def _as_typed(caller_id: str) -> str:
    """A call's caller ID as someone would type it: as it is when it reads as a phone number ("+971 50 123 4567"),
    otherwise its digits (from '"Name" <sip:+97150…@pbx>')."""
    text = " ".join(caller_id.split())
    if len(text) <= call_blocking.LABEL_MAX and call_blocking._TYPED.fullmatch(text):
        return text
    key = call_blocking.number_key(caller_id)
    return f"+{key}" if not key.startswith("0") and len(key) > 8 else key


# ------------------------------------------------------------------ the platform's blocklist (operators)


@router.get("/api/system/call-blocking", response_model=PlatformOut)
def read_platform(db: Session = Depends(get_db), _user: User = Depends(platform_operator)):
    return PlatformOut(entries=[EntryOut.of(e) for e in call_blocking.listed(db, None)])


@router.post("/api/system/call-blocking/entries", response_model=EntryOut, status_code=status.HTTP_201_CREATED)
@limiter.limit(WRITE_LIMIT)
def add_platform_entry(body: EntryIn, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(platform_operator)):
    if body.list != call_blocking.BLOCK:
        raise field_error("list", "The platform keeps a blocklist only. Allow numbers in each organisation.", 422)
    entry = call_blocking.add(db, None, list_name=call_blocking.BLOCK, kind=body.kind, number=body.number,
                              note=body.note, source="manual", created_by=_who(user))
    audit_service.record(db, "call_block.platform_added", actor=user, actor_role="super_admin", request=request,
                         tenant_id=None, details=call_blocking.describe(entry))
    db.commit()
    return EntryOut.of(entry)


@router.delete("/api/system/call-blocking/entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit(WRITE_LIMIT)
def remove_platform_entry(entry_id: int, request: Request, db: Session = Depends(get_db),
                          user: User = Depends(platform_operator)):
    entry = call_blocking.find(db, None, entry_id)
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, ENTRY_NOT_FOUND)
    audit_service.record(db, "call_block.platform_removed", actor=user, actor_role="super_admin", request=request,
                         tenant_id=None, details=call_blocking.describe(entry))
    db.delete(entry)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
