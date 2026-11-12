"""The public API, version 1 (#40): other systems read an organisation's calls and messages with an API token.

Authorization: Bearer kv_… is the only way in: these routes never read the session cookies, so the dashboard's CSRF
check doesn't apply to them (middleware/csrf.py). Every answer is limited to the token's own organisation, and each
route needs its scope. docs/api.md is the reference (the OpenAPI page is off in production).
"""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Generic, Literal, TypeVar
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, field_serializer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import get_db
from backend.models import ApiToken, CallLog, Disposition, Tenant
from backend.services import api_tokens, audit_service, local_time
from backend.services.call_service import CallLogFilters, scoped_query

router = APIRouter(prefix="/api/v1", tags=["public-api"])

CALL_NOT_FOUND = "Call not found"
MESSAGE_NOT_FOUND = "Message not found"


@dataclass(frozen=True)
class TokenScope:
    """What call_service's queries need of a scope: the token's organisation, every department."""
    token: ApiToken
    tenant: Tenant
    departments: None = None

    @property
    def tenant_id(self) -> int:
        return self.tenant.id

    @property
    def zone(self) -> ZoneInfo:
        return local_time.zone(self.tenant.time_zone or "UTC")


def token_scope(needed: str) -> Callable[..., TokenScope]:
    def dependency(request: Request, db: Session = Depends(get_db)) -> TokenScope:
        token, tenant = api_tokens.authenticate(db, request.headers.get("authorization"))
        api_tokens.check_rate(token)
        if needed not in (token.scopes or []):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"This token doesn't have the {needed} scope.")
        return TokenScope(token, tenant)

    return dependency


def _utc(value: datetime | None) -> str | None:
    return None if value is None else value.replace(microsecond=0).isoformat() + "Z"


class ApiCall(BaseModel):
    id: int
    call_uuid: str | None
    started_at: datetime
    ended_at: datetime | None
    duration_seconds: int
    caller_number: str
    caller_name: str | None
    caller_company: str | None
    reference: str | None
    reason: str | None
    outcome: str
    transferred_to: str | None
    is_test: bool

    @field_serializer("started_at", "ended_at")
    def _times(self, value: datetime | None) -> str | None:
        return _utc(value)


class ApiCallDetail(ApiCall):
    summary: str | None
    action_items: list[str]
    message: str | None
    callback_number: str | None
    returned_at: datetime | None

    @field_serializer("returned_at")
    def _returned(self, value: datetime | None) -> str | None:
        return _utc(value)


class ApiMessage(BaseModel):
    id: int
    call_uuid: str | None
    started_at: datetime
    caller_number: str
    caller_name: str | None
    caller_company: str | None
    callback_number: str | None
    message: str | None
    returned_at: datetime | None

    @field_serializer("started_at", "returned_at")
    def _times(self, value: datetime | None) -> str | None:
        return _utc(value)


T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


def _call(log: CallLog) -> dict:
    return {"id": log.id, "call_uuid": log.call_uuid, "started_at": log.started_at, "ended_at": log.ended_at,
            "duration_seconds": log.duration_seconds, "caller_number": log.caller_id, "caller_name": log.caller_name,
            "caller_company": log.caller_company, "reference": log.reference_number, "reason": log.intent_detected,
            "outcome": log.disposition.value, "transferred_to": log.transferred_to_extension, "is_test": log.is_test}


def _detail(log: CallLog) -> ApiCallDetail:
    return ApiCallDetail(**_call(log), summary=log.ai_summary, action_items=list(log.action_items or []),
                         message=log.voicemail_message, callback_number=log.callback_number,
                         returned_at=log.returned_at)


def _message(log: CallLog) -> ApiMessage:
    return ApiMessage(id=log.id, call_uuid=log.call_uuid, started_at=log.started_at, caller_number=log.caller_id,
                      caller_name=log.caller_name, caller_company=log.caller_company,
                      callback_number=log.callback_number, message=log.voicemail_message, returned_at=log.returned_at)


def _page(db: Session, query, page: int, page_size: int) -> tuple[list[CallLog], int]:
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(CallLog.started_at.desc(), CallLog.id.desc())
                      .offset((page - 1) * page_size).limit(page_size)).all()
    return list(rows), total


@router.get("/calls", response_model=Page[ApiCall])
def list_calls(
    date_from: date | None = None,
    date_to: date | None = None,
    outcome: Disposition | None = None,
    caller_number: Annotated[str | None, Query(max_length=64)] = None,
    include_tests: bool = False,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    db: Session = Depends(get_db),
    scope: TokenScope = Depends(token_scope("calls:read")),
):
    """Newest first. Dates are the organisation's own calendar days, both included."""
    query = scoped_query(scope, CallLogFilters(caller_id=caller_number, disposition=outcome,
                                               date_from=date_from, date_to=date_to))
    if not include_tests:
        query = query.where(CallLog.is_test.is_(False))
    rows, total = _page(db, query, page, page_size)
    return Page[ApiCall](items=[ApiCall(**_call(r)) for r in rows], total=total, page=page, page_size=page_size)


def _in_scope(db: Session, scope: TokenScope, call_id: int, detail: str) -> CallLog:
    log = db.scalar(select(CallLog).where(CallLog.id == call_id, CallLog.tenant_id == scope.tenant.id))
    if log is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail)
    return log


@router.get("/calls/{call_id}", response_model=ApiCallDetail)
def get_call(call_id: int, db: Session = Depends(get_db), scope: TokenScope = Depends(token_scope("calls:read"))):
    return _detail(_in_scope(db, scope, call_id, CALL_NOT_FOUND))


@router.get("/messages", response_model=Page[ApiMessage])
def list_messages(
    state: Literal["waiting", "returned", "all"] = "waiting",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    db: Session = Depends(get_db),
    scope: TokenScope = Depends(token_scope("messages:read")),
):
    """Messages callers left (voicemail calls), newest first: waiting (nobody has rung back yet), returned or all."""
    query = scoped_query(scope, CallLogFilters()).where(CallLog.disposition == Disposition.voicemail,
                                                        CallLog.is_test.is_(False))
    if state == "waiting":
        query = query.where(CallLog.returned_at.is_(None))
    elif state == "returned":
        query = query.where(CallLog.returned_at.is_not(None))
    rows, total = _page(db, query, page, page_size)
    return Page[ApiMessage](items=[_message(r) for r in rows], total=total, page=page, page_size=page_size)


@router.post("/messages/{call_id}/returned", status_code=status.HTTP_204_NO_CONTENT)
def mark_returned(call_id: int, request: Request, db: Session = Depends(get_db),
                  scope: TokenScope = Depends(token_scope("messages:write"))):
    """Mark a message as returned (the caller has been rung back). Doing it again changes nothing."""
    log = _in_scope(db, scope, call_id, MESSAGE_NOT_FOUND)
    if log.disposition != Disposition.voicemail or log.is_test:
        raise HTTPException(status.HTTP_404_NOT_FOUND, MESSAGE_NOT_FOUND)
    if log.returned_at is None:
        log.returned_at = utcnow()
        audit_service.record(db, "call_logs.message_returned", tenant_id=log.tenant_id, actor_role="api_token",
                             request=request, target_type="call_log", target_id=log.id,
                             details={"via": "API", "name": scope.token.name, "prefix": f"kv_{scope.token.lookup}"})
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
