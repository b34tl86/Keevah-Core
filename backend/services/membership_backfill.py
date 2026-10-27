"""The first start after the upgrade: everyone moves into a membership of their organisation, once.

What each person becomes (design: "Data model → Migration"):
- an operator (super admin): nothing, they're in no organisation;
- an admin: Admin, with every switch on; in each organisation, one admin becomes its Owner (below);
- a viewer: Staff, with transcripts on and export off, as today;
- a switched-off account: the same role, with the membership switched off;
- an invite not yet accepted: a membership not yet accepted, with the invite copied, and the account marked as
  needing a password.

The Owner of each organisation is the oldest switched-on admin who has accepted; failing that, the oldest
switched-on admin still invited; failing that, the oldest switched-off admin, who stays switched off. Where there's
no admin at all, nobody is made Owner: making a viewer one would widen a permission. The operator is told (a
warning, a tenant.owner_missing audit line and "Needs an owner" on the Organisations list) and chooses one.

One transaction behind the SystemSetting flag FLAG_V1: a second start does nothing, and a failure halfway leaves
nothing behind (the next start tries again). Each step is also safe to repeat on its own: inserts ignore people
who already have a membership, links are re-keyed only where they have no organisation, and an Owner is chosen
only where there's none.

Then, once v1 is done (in this start or an earlier one), v2 behind FLAG_V2: an account that moved into a membership is
switched on, because being switched off now lives on the membership (v1 copied it there) and sign-in reads it there.
Their sessions were revoked when they were switched off. An operator's switch for the login itself starts afresh.
"""
import logging
from dataclasses import dataclass

from sqlalchemy import case, select, text
from sqlalchemy.orm import Session

from backend.models import MemberRole, Membership, SystemSetting, Tenant
from backend.services import audit_service

log = logging.getLogger(__name__)

FLAG_V1 = "memberships_backfilled_v1"
FLAG_V2 = "memberships_backfilled_v2"

# Invited and not yet accepted: an invite went out, or it couldn't be sent.
_INVITED = "(invite_sent_at IS NOT NULL OR invite_failed)"
# Accounts in the old shape still without a membership in their organisation.
_UNMOVED = """
    SELECT id FROM users
    WHERE tenant_id IS NOT NULL AND role IN ('admin', 'viewer')
      AND NOT EXISTS (SELECT 1 FROM memberships m WHERE m.user_id = users.id AND m.tenant_id = users.tenant_id)
    ORDER BY id
"""


@dataclass(frozen=True)
class BackfillReport:
    ran: bool
    memberships: int  # made
    owners: int  # chosen
    owner_missing: tuple[int, ...]  # the organisations left without an Owner
    skipped: tuple[int, ...] = ()  # accounts the insert couldn't move (a row breaking a constraint): logged as errors


def backfill(db: Session) -> BackfillReport:
    """Run at start-up (after call_tally.backfill): v1 once, then v2 once. Reports v1. Re-raises any error, with that
    step rolled back; v2 never runs before v1 has."""
    report = _backfill_v1(db)
    _backfill_v2(db)
    return report


def _backfill_v2(db: Session) -> None:
    """Switch on every old-style account that has a membership in its own organisation, once, after v1. An account
    without one (v1 couldn't move it) keeps its switch-off: it has nowhere else to keep it."""
    if db.get(SystemSetting, FLAG_V1) is None or db.get(SystemSetting, FLAG_V2) is not None:
        return
    try:
        switched_on = db.execute(text("""
            UPDATE users SET is_active = 1
            WHERE role IN ('admin', 'viewer') AND is_active = 0
              AND EXISTS (SELECT 1 FROM memberships m WHERE m.user_id = users.id AND m.tenant_id = users.tenant_id)
        """)).rowcount
        db.add(SystemSetting(key=FLAG_V2, value={"done": True}))
        db.commit()
    except BaseException:
        db.rollback()
        raise
    if switched_on:
        log.info("Switched %d accounts on: who is switched off now lives on their memberships", switched_on)


def _backfill_v1(db: Session) -> BackfillReport:
    if db.get(SystemSetting, FLAG_V1) is not None:
        return BackfillReport(False, 0, 0, ())
    try:
        eligible = len(db.execute(text(_UNMOVED)).all())
        made = _copy_people(db)
        skipped = tuple(db.scalars(text(_UNMOVED)))
        _rekey_invite_links(db)
        owners, missing = _promote_owners(db)
        for tenant in missing:
            audit_service.record(db, "tenant.owner_missing", tenant_id=tenant.id, details={"name": tenant.name})
        audit_service.record(db, "membership.backfilled", tenant_id=None,
                             details={"memberships": made, "owners": owners, "owner_missing": len(missing)})
        db.add(SystemSetting(key=FLAG_V1, value={"done": True}))
        db.commit()
    except BaseException:
        db.rollback()
        raise
    if skipped or made != eligible:
        log.error("Moved %d of %d people into memberships. The database refused the rest; these accounts have no "
                  "membership (user ids): %s", made, eligible, ", ".join(map(str, skipped)) or "-")
    for tenant in missing:
        log.warning("No Owner for the organisation %r (id %d): it has no admin who could own it. Choose one.",
                    tenant.name, tenant.id)
    return BackfillReport(True, made, owners, tuple(t.id for t in missing), skipped)


def _copy_people(db: Session) -> int:
    """A membership for every admin and viewer, in their organisation. Returns how many were made. INSERT OR IGNORE
    passes over a row that breaks a constraint (an empty created_at, say) without a word: backfill() counts who is
    still without one and reports them."""
    made = db.execute(text(f"""
        INSERT OR IGNORE INTO memberships
            (user_id, tenant_id, role, can_read_transcripts, can_export, departments, is_active, created_at,
             accepted_at, invite_sent_at, invite_failed)
        SELECT id, tenant_id,
               CASE role WHEN 'admin' THEN 'admin' ELSE 'staff' END,
               1,
               CASE role WHEN 'admin' THEN 1 ELSE 0 END,
               NULL,
               is_active, created_at,
               CASE WHEN {_INVITED} THEN NULL ELSE created_at END,
               invite_sent_at, invite_failed
        FROM users
        WHERE tenant_id IS NOT NULL AND role IN ('admin', 'viewer')
    """)).rowcount
    db.execute(text(f"""
        UPDATE users SET needs_password = 1
        WHERE tenant_id IS NOT NULL AND role IN ('admin', 'viewer') AND {_INVITED}
    """))
    return made


def _rekey_invite_links(db: Session) -> None:
    """Invite links from before the upgrade name no organisation: give each its person's, so it keeps working."""
    db.execute(text("""
        UPDATE verification_codes
        SET target = CAST((SELECT tenant_id FROM users WHERE users.id = verification_codes.user_id) AS TEXT)
        WHERE purpose = 'invite' AND target IS NULL
    """))


def _promote_owners(db: Session) -> tuple[int, list[Tenant]]:
    """Make one admin the Owner of each organisation that has no Owner. Returns how many were made, and the
    organisations with no admin to make Owner."""
    owned = set(db.scalars(select(Membership.tenant_id).where(Membership.role == MemberRole.owner)))
    preference = case(
        (Membership.is_active.is_(True) & Membership.accepted_at.is_not(None), 0),  # on and accepted
        (Membership.is_active.is_(True), 1),  # on, invite still pending
        else_=2,  # switched off: stays switched off
    )
    made, missing = 0, []
    for tenant in db.scalars(select(Tenant).order_by(Tenant.id)):
        if tenant.id in owned:
            continue
        candidate = db.scalars(
            select(Membership).where(Membership.tenant_id == tenant.id, Membership.role == MemberRole.admin)
            .order_by(preference, Membership.created_at, Membership.id).limit(1)).first()
        if candidate is None:
            missing.append(tenant)
            continue
        candidate.role = MemberRole.owner
        made += 1
    db.flush()
    return made, missing
