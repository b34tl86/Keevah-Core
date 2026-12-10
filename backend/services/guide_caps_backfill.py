"""The upgrade that gives every custom role About Keevah and Ask for help, once.

The built-in roles hold guide.view and guide.ask from the code. Custom roles are stored rows, so each gets both here,
audited as role.updated with no actor, noted "upgrade". After this a role may drop either and stays without.

One transaction behind the SystemSetting flag FLAG: a second start does nothing, and a failure halfway leaves nothing
behind (the next start tries again).
"""
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import Role, SystemSetting
from backend.permissions import Cap, parse_caps
from backend.services import audit_service

log = logging.getLogger(__name__)

FLAG = "guide_caps_backfilled_v1"
GUIDE = {Cap.GUIDE_VIEW, Cap.GUIDE_ASK}


def backfill(db: Session) -> None:
    if db.get(SystemSetting, FLAG) is not None:
        return
    try:
        changed = 0
        for role in db.scalars(select(Role).where(Role.is_builtin.is_(False)).order_by(Role.id)):
            before = sorted(role.caps)
            have = parse_caps(role.caps)
            if GUIDE <= have:
                continue
            role.caps = sorted(c.value for c in have | GUIDE)
            role.updated_at = utcnow()
            audit_service.record(db, "role.updated", tenant_id=role.tenant_id, target_type="role", target_id=role.id,
                                 details={"name": role.name, "note": "upgrade: About Keevah and Ask for help added",
                                          "caps": {"before": before, "after": list(role.caps)}})
            changed += 1
        db.add(SystemSetting(key=FLAG, value={"done": True}))
        db.commit()
    except BaseException:
        db.rollback()
        raise
    if changed:
        log.info("Gave About Keevah and Ask for help to %d custom roles", changed)
