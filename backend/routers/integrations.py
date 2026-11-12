"""Settings → Webhooks and Settings → API tokens (#40): Owners, Admins and operators (Cap.INTEGRATIONS_MANAGE).

A webhook's secret and an API token are shown once, in the answer that makes them, and never again. Making or
changing either is in the audit log; neither the secret nor the token ever is.
"""
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import get_db, org_scope
from backend.middleware.rate_limit import limiter
from backend.models import ApiToken, Webhook, WebhookDelivery
from backend.permissions import Cap
from backend.services import api_tokens, audit_service, webhooks
from backend.services.errors import field_error
from backend.services.scope import OrgScope

router = APIRouter(prefix="/api/tenants/{tenant_id}", tags=["integrations"])
MANAGE = org_scope(Cap.INTEGRATIONS_MANAGE)
WRITE_LIMIT = "30/minute"
WEBHOOK_NOT_FOUND = "Webhook not found"
DELIVERY_NOT_FOUND = "Delivery not found"
TOKEN_NOT_FOUND = "API token not found"
EVERY_DEPARTMENT = ("Only someone who sees every department's calls can set this up: it sends or reads all of "
                    "them.")
NO_TRANSCRIPTS = "You can't read transcripts, so you can't send them to another system."

Event = Literal["call.started", "call.ended", "message.taken", "call.transferred", "appointment.booked",
                "appointment.rescheduled", "appointment.cancelled"]
Scope = Literal["calls:read", "messages:read", "messages:write"]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]
Url = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


# ------------------------------------------------------------------ shapes


class WebhookIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: Url
    description: Description = ""
    events: Annotated[list[Event], Field(min_length=1, max_length=len(webhooks.EVENTS))]
    include_transcript: bool = False


class WebhookChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: Url | None = None
    description: Description | None = None
    events: Annotated[list[Event], Field(min_length=1, max_length=len(webhooks.EVENTS))] | None = None
    include_transcript: bool | None = None
    is_active: bool | None = None


class WebhookOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    url: str
    description: str
    events: list[str]
    include_transcript: bool
    is_active: bool
    disabled_reason: str | None
    consecutive_failures: int
    last_success_at: datetime | None
    last_failure_at: datetime | None
    created_at: datetime
    created_by: str | None


class WebhookWithSecret(WebhookOut):
    secret: str  # shown once


class SecretOut(BaseModel):
    secret: str


class DeliveryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    event: str
    event_id: str
    status: str
    attempts: int
    next_attempt_at: datetime | None
    last_status_code: int | None
    last_error: str | None
    last_duration_ms: int | None
    history: list[dict]
    created_at: datetime
    delivered_at: datetime | None


class TokenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    scopes: Annotated[list[Scope], Field(min_length=1, max_length=len(api_tokens.SCOPES))]
    expires_in_days: Literal[30, 90, 365] | None = 90


class TokenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    prefix: str
    scopes: list[str]
    expires_at: datetime | None
    created_at: datetime
    created_by: str | None
    last_used_at: datetime | None
    revoked_at: datetime | None


class TokenWithSecret(TokenOut):
    token: str  # shown once


def _token_out(row: ApiToken, cls=TokenOut, **extra):
    return cls(id=row.id, name=row.name, prefix=f"kv_{row.lookup}", scopes=row.scopes, expires_at=row.expires_at,
               created_at=row.created_at, created_by=row.created_by, last_used_at=row.last_used_at,
               revoked_at=row.revoked_at, **extra)


# ------------------------------------------------------------------ helpers


def _who(scope: OrgScope) -> str:
    return scope.user.full_name or scope.user.email


def _site(url: str) -> str:
    """What the audit log says about an address: its site only. A Zapier or Make address's path is its secret."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.hostname or ''}"


def _audit(db: Session, scope: OrgScope, request: Request, action: str, target_id: int, details: dict) -> None:
    audit_service.record_in(db, scope, action, request=request, target_type=action.split(".")[0],
                            target_id=target_id, details=details)


def _sees_everything(scope: OrgScope) -> None:
    if scope.departments is not None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, EVERY_DEPARTMENT)


def _check_url(url: str) -> str:
    if problem := webhooks.url_problem(url):
        raise field_error("url", problem, 422)
    return url.strip()


def _webhook(db: Session, scope: OrgScope, webhook_id: int) -> Webhook:
    hook = db.get(Webhook, webhook_id)
    if hook is None or hook.tenant_id != scope.tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, WEBHOOK_NOT_FOUND)
    return hook


def _name(hook: Webhook) -> str:
    return hook.description or _site(hook.url)


# ------------------------------------------------------------------ webhooks


@router.get("/webhooks", response_model=list[WebhookOut])
def list_webhooks(db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    return db.scalars(select(Webhook).where(Webhook.tenant_id == scope.tenant_id).order_by(Webhook.id)).all()


@router.post("/webhooks", response_model=WebhookWithSecret, status_code=status.HTTP_201_CREATED)
@limiter.limit(WRITE_LIMIT)
def add_webhook(body: WebhookIn, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    _sees_everything(scope)
    if body.include_transcript and not scope.can(Cap.CALLS_TRANSCRIPTS):
        raise HTTPException(status.HTTP_403_FORBIDDEN, NO_TRANSCRIPTS)
    url = _check_url(body.url)
    count = db.scalar(select(func.count()).select_from(Webhook).where(Webhook.tenant_id == scope.tenant_id))
    if count >= webhooks.MAX_WEBHOOKS:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Up to {webhooks.MAX_WEBHOOKS} webhooks per organisation.")
    secret = webhooks.new_secret()
    hook = Webhook(tenant_id=scope.tenant_id, url=url, description=body.description,
                   events=sorted(set(body.events), key=webhooks.EVENTS.index), secret=secret,
                   include_transcript=body.include_transcript, created_by=_who(scope))
    db.add(hook)
    db.flush()
    _audit(db, scope, request, "webhook.created", hook.id, {
        "webhook": _name(hook), "site": _site(url), "events": hook.events, "transcript": hook.include_transcript})
    db.commit()
    db.refresh(hook)
    return WebhookWithSecret(**WebhookOut.model_validate(hook).model_dump(), secret=secret)


@router.patch("/webhooks/{webhook_id}", response_model=WebhookOut)
@limiter.limit(WRITE_LIMIT)
def change_webhook(webhook_id: int, body: WebhookChange, request: Request, db: Session = Depends(get_db),
                   scope: OrgScope = Depends(MANAGE)):
    hook = _webhook(db, scope, webhook_id)
    _sees_everything(scope)
    if body.include_transcript and not hook.include_transcript and not scope.can(Cap.CALLS_TRANSCRIPTS):
        raise HTTPException(status.HTTP_403_FORBIDDEN, NO_TRANSCRIPTS)
    changes: dict[str, list] = {}
    if body.url is not None and body.url.strip() != hook.url:
        url = _check_url(body.url)
        changes["site"] = [_site(hook.url), _site(url)]
        hook.url = url
    if body.description is not None and body.description != hook.description:
        changes["description"] = [hook.description, body.description]
        hook.description = body.description
    if body.events is not None:
        events = sorted(set(body.events), key=webhooks.EVENTS.index)
        if events != hook.events:
            changes["events"] = [hook.events, events]
            hook.events = events
    if body.include_transcript is not None and body.include_transcript != hook.include_transcript:
        changes["transcript"] = [hook.include_transcript, body.include_transcript]
        hook.include_transcript = body.include_transcript
    if body.is_active is not None and body.is_active != hook.is_active:
        changes["on"] = [hook.is_active, body.is_active]
        hook.is_active = body.is_active
        # Either way a fresh start: switched off by hand has no reason to show; what it still had to send is
        # dropped by the delivery job.
        hook.consecutive_failures, hook.failing_since, hook.disabled_reason = 0, None, None
    if changes:
        _audit(db, scope, request, "webhook.updated", hook.id, {"webhook": _name(hook), "changes": changes})
    db.commit()
    db.refresh(hook)
    return hook


@router.delete("/webhooks/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_webhook(webhook_id: int, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    hook = _webhook(db, scope, webhook_id)
    _audit(db, scope, request, "webhook.deleted", hook.id, {"webhook": _name(hook), "site": _site(hook.url)})
    db.delete(hook)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/webhooks/{webhook_id}/secret", response_model=SecretOut)
@limiter.limit(WRITE_LIMIT)
def rotate_secret(webhook_id: int, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    """A new signing secret, at once: the old one stops working now."""
    hook = _webhook(db, scope, webhook_id)
    hook.secret = webhooks.new_secret()
    _audit(db, scope, request, "webhook.secret_rotated", hook.id, {"webhook": _name(hook)})
    db.commit()
    return SecretOut(secret=hook.secret)


@router.post("/webhooks/{webhook_id}/test", response_model=DeliveryOut, status_code=status.HTTP_202_ACCEPTED)
@limiter.limit(WRITE_LIMIT)
def send_test(webhook_id: int, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    """Queue a sample event to this webhook; the delivery log shows how it went within a few seconds."""
    hook = _webhook(db, scope, webhook_id)
    if not hook.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, "Switch the webhook on first.")
    delivery = webhooks.queue_test(db, hook)
    db.commit()
    db.refresh(delivery)
    return delivery


@router.get("/webhooks/{webhook_id}/deliveries", response_model=list[DeliveryOut])
def list_deliveries(webhook_id: int, limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db),
                    scope: OrgScope = Depends(MANAGE)):
    hook = _webhook(db, scope, webhook_id)
    return db.scalars(select(WebhookDelivery).where(WebhookDelivery.webhook_id == hook.id)
                      .order_by(WebhookDelivery.id.desc()).limit(limit)).all()


@router.post("/webhooks/{webhook_id}/deliveries/{delivery_id}/resend", response_model=DeliveryOut,
             status_code=status.HTTP_202_ACCEPTED)
@limiter.limit(WRITE_LIMIT)
def resend_delivery(webhook_id: int, delivery_id: int, request: Request, db: Session = Depends(get_db),
                    scope: OrgScope = Depends(MANAGE)):
    hook = _webhook(db, scope, webhook_id)
    delivery = db.get(WebhookDelivery, delivery_id)
    if delivery is None or delivery.webhook_id != hook.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, DELIVERY_NOT_FOUND)
    if not hook.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, "Switch the webhook on first.")
    if delivery.status == "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, "This one is still being sent.")
    again = webhooks.resend(db, delivery)
    db.commit()
    db.refresh(again)
    return again


# ------------------------------------------------------------------ API tokens


@router.get("/api-tokens", response_model=list[TokenOut])
def list_tokens(db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    rows = db.scalars(select(ApiToken).where(ApiToken.tenant_id == scope.tenant_id)
                      .order_by(ApiToken.revoked_at.is_not(None), ApiToken.id.desc())).all()
    return [_token_out(r) for r in rows]


@router.post("/api-tokens", response_model=TokenWithSecret, status_code=status.HTTP_201_CREATED)
@limiter.limit(WRITE_LIMIT)
def add_token(body: TokenIn, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    _sees_everything(scope)
    missing = [s for s in body.scopes if not scope.can(api_tokens.SCOPES[s])]
    if missing:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"You can't give a token {missing[0]}: you can't do that "
                                                       "yourself.")
    now = utcnow()
    live = db.scalar(select(func.count()).select_from(ApiToken).where(
        ApiToken.tenant_id == scope.tenant_id, ApiToken.revoked_at.is_(None),
        (ApiToken.expires_at.is_(None)) | (ApiToken.expires_at > now)))
    if live >= api_tokens.MAX_TOKENS:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Up to {api_tokens.MAX_TOKENS} tokens per organisation. Revoke one you don't use.")
    row, token = api_tokens.create(db, scope.tenant_id, body.name, list(body.scopes), body.expires_in_days, _who(scope))
    db.flush()
    _audit(db, scope, request, "api_token.created", row.id, {
        "name": row.name, "prefix": f"kv_{row.lookup}", "scopes": row.scopes,
        "expires": row.expires_at.date().isoformat() if row.expires_at else "never"})
    db.commit()
    db.refresh(row)
    return _token_out(row, TokenWithSecret, token=token)


@router.delete("/api-tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_token(token_id: int, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    row = db.get(ApiToken, token_id)
    if row is None or row.tenant_id != scope.tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, TOKEN_NOT_FOUND)
    if row.revoked_at is None:
        row.revoked_at = utcnow()
        _audit(db, scope, request, "api_token.revoked", row.id, {"name": row.name, "prefix": f"kv_{row.lookup}"})
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
