"""An organisation's report epoch: every erase increases it, and a background download that began before it is never
marked ready (its file may hold what was erased). Bumping adds no commit: it belongs to the erase's own transaction."""
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.models import Tenant


def bump(db: Session, tenant_id: int) -> None:
    db.execute(update(Tenant).where(Tenant.id == tenant_id).values(report_epoch=Tenant.report_epoch + 1)
               .execution_options(synchronize_session=False))


def current(db: Session, tenant_id: int) -> int:
    return db.scalar(select(Tenant.report_epoch).where(Tenant.id == tenant_id).execution_options(populate_existing=True)) or 0
