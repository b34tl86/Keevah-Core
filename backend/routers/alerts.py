"""Super-admin only: the incident history (System page → Alerts) and a test alert."""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import SUPER_ADMIN_ONLY, get_db, require_role
from backend.middleware.rate_limit import limiter
from backend.models import Incident, Tenant, User
from backend.services import audit_service
from backend.services.notifications import Notice, notify_operators
from backend.services.public_links import public_url

router = APIRouter(prefix="/api/system", tags=["alerts"])
TEST_ALERT_LIMIT = "10/minute"  # each one emails every super admin
RECENT_LIMIT = 500


class IncidentOut(BaseModel):
    id: int
    key: str
    tenant_id: int | None
    tenant_name: str | None
    title: str
    detail: str
    opened_at: datetime
    closed_at: datetime | None


def _out(incident: Incident, tenant_name: str | None) -> IncidentOut:
    return IncidentOut(id=incident.id, key=incident.key, tenant_id=incident.tenant_id, tenant_name=tenant_name,
                       title=incident.title, detail=incident.detail, opened_at=incident.opened_at,
                       closed_at=incident.closed_at)


@router.get("/incidents")
def incidents(days: int = Query(30, ge=1, le=365), db: Session = Depends(get_db),
              _user: User = Depends(require_role(SUPER_ADMIN_ONLY))):
    """Everything open, and what closed in the last `days` days; newest first."""
    since = utcnow() - timedelta(days=days)
    query = (select(Incident, Tenant.name).outerjoin(Tenant, Tenant.id == Incident.tenant_id)
             .order_by(Incident.opened_at.desc(), Incident.id.desc()))
    open_ = db.execute(query.where(Incident.closed_at.is_(None))).all()  # at most one per check and organisation
    recent = db.execute(query.where(Incident.closed_at >= since).limit(RECENT_LIMIT)).all()
    return {"open": [_out(i, name) for i, name in open_], "recent": [_out(i, name) for i, name in recent]}


@router.post("/alerts/test", status_code=status.HTTP_202_ACCEPTED)
@limiter.limit(TEST_ALERT_LIMIT)
def send_test_alert(request: Request, response: Response, db: Session = Depends(get_db),
                    user: User = Depends(require_role(SUPER_ADMIN_ONLY))):
    """Send a test alert to every active super admin, the way outage alerts go. Returns how many were sent."""
    notice = Notice("Keevah: Test alert",
                    ["This is a test alert from Keevah. Outage alerts reach you the same way."],
                    severity="info", link=public_url("/system"))
    results = notify_operators(db, notice)
    sent = sum(1 for _, ok, _ in results if ok)
    audit_service.record(db, "alert.test_sent", tenant_id=None, actor_role="super_admin", actor=user, request=request,
                         outcome="success" if sent else "failure",
                         details={"sent": sent, "recipients": len(results)})
    db.commit()
    return {"sent": sent}
