"""The setup checklist: what an organisation still has to do before its receptionist is ready for real calls."""
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import AuditEvent, Tenant, TestCall
from backend.services import asterisk_config
from backend.services.email_service import resolve_smtp_config
from backend.services.knowledge.index import has_knowledge


class Item(BaseModel):
    key: str
    label: str
    done: bool
    required: bool
    link: str
    detail: str | None = None


class Setup(BaseModel):
    items: list[Item]
    required_done: int
    required_total: int


def _latest_pbx_test(db: Session, tenant: Tenant) -> str | None:
    """The outcome of the organisation's most recent PBX connection test, or None if it has never been tested."""
    return db.scalar(
        select(AuditEvent.outcome)
        .where(AuditEvent.tenant_id == tenant.id, AuditEvent.action == "tenant.pbx_tested")
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(1))


def _has_finished_test_call(db: Session, tenant: Tenant) -> bool:
    return db.scalar(select(TestCall.id).where(TestCall.tenant_id == tenant.id, TestCall.status == "finished")
                     .limit(1)) is not None


def _wiring_done(tenant: Tenant) -> bool:
    """The trunk and route names; and, where Keevah writes Asterisk's configuration, the AI's SIP extension and password
    too, without which there is no trunk to register."""
    named = bool(tenant.asterisk_trunk and tenant.asterisk_context)
    if not asterisk_config.enabled():
        return named
    return named and bool(tenant.sip_extension and tenant.sip_password_enc)


def build(db: Session, tenant: Tenant) -> Setup:
    pbx = _latest_pbx_test(db, tenant)
    pbx_detail = {"failure": "The last connection test failed.", None: "Not tested yet."}.get(pbx)
    rows = [
        ("wiring", "Phone system wiring entered", _wiring_done(tenant), True,
         "/settings/phone-system#pbx", None),
        ("pbx", "PBX connection tested", pbx == "success", True, "/settings/phone-system#pbx", pbx_detail),
        ("receptionist", "Receptionist named, with a voice",
         bool((tenant.receptionist_name or "").strip() and (tenant.ai_voice or "").strip()), True,
         "/settings/receptionist#receptionist", None),
        ("departments", "At least one department added", bool(tenant.department_extensions), True,
         "/settings/departments#departments", None),
        ("email", "Call summaries can be emailed",
         bool((tenant.notification_email or "").strip() and resolve_smtp_config(db, tenant)), True,
         "/settings/email-summaries#notifications", None),
        ("test_call", "Test call completed", _has_finished_test_call(db, tenant), True,
         "/settings/setup#test-call", None),
        ("hours", "Opening hours set", bool(tenant.opening_hours), False, "/settings/hours#hours", None),
        ("knowledge", "Knowledge added", has_knowledge(db, tenant.id), False, "/settings/knowledge", None),
    ]
    items = [Item(key=k, label=label, done=done, required=req, link=link, detail=None if done else detail)
             for k, label, done, req, link, detail in rows]
    required = [i for i in items if i.required]
    return Setup(items=items, required_done=sum(i.done for i in required), required_total=len(required))
