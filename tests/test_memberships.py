"""The last-Owner guard (backend/services/memberships.py): no change takes an organisation from an active Owner
to none. It counts again after the change is flushed, under the database's write lock, so two Owners demoting
each other at the same moment can't both get through."""
import itertools
import threading

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from backend.database import Base, get_engine
from backend.models import MemberRole, Membership
from backend.services import roles
from backend.services.memberships import (
    LAST_OWNER,
    active_owner_count,
    owner_guard,
    pending_membership,
)
from tests.conftest import make_member, make_tenant

_numbers = itertools.count(1)


def add_owner(db, tenant, **kw) -> Membership:
    return make_member(db, tenant, f"owner{next(_numbers)}@harbourline.test", MemberRole.owner, **kw).memberships[0]


def test_owner_guard_refuses_the_last_active_owner_going(db, tenant):
    m = add_owner(db, tenant)
    with pytest.raises(HTTPException) as e, owner_guard(db, tenant.id):
        roles.assign(m, roles.builtin(db, "admin"))
    assert (e.value.status_code, e.value.detail) == (409, LAST_OWNER)


def test_owner_guard_allows_it_while_another_owner_stays(db, tenant):
    m, _other = add_owner(db, tenant), add_owner(db, tenant)
    with owner_guard(db, tenant.id):
        roles.assign(m, roles.builtin(db, "admin"))
    assert active_owner_count(db, tenant.id) == 1


def test_owner_guard_allows_an_organisation_that_never_had_an_owner(db, tenant):
    staff = make_member(db, tenant, "s@test.com", MemberRole.staff).memberships[0]
    with owner_guard(db, tenant.id):
        staff.is_active = False  # 0 -> 0 raises nothing
    assert active_owner_count(db, tenant.id) == 0


def test_active_owner_count_ignores_pending_switched_off_and_closed_accounts(db, tenant):
    add_owner(db, tenant)
    add_owner(db, tenant, accepted=False)  # invited, not yet accepted
    add_owner(db, tenant, is_active=False)  # switched off in this organisation
    closed = add_owner(db, tenant)
    closed.user.is_active = False  # the account itself is off
    db.commit()
    add_owner(db, make_tenant(db, "Bluebay Clinic", "bluebay"))  # another organisation's
    assert active_owner_count(db, tenant.id) == 1


def test_two_owners_demoting_each_other_at_once_one_is_refused(tmp_path):
    """A file database and two sessions in two threads: both count two Owners before either writes, and each
    demotes the other. The one that flushes second waits for the first's write lock, counts again and is refused."""
    engine = get_engine(f"sqlite:///{tmp_path / 'race.db'}")  # WAL and foreign keys, as the app's own
    Base.metadata.create_all(engine)
    with Session(engine) as setup:
        tenant = make_tenant(setup, "Harbourline Logistics", "harbourline")
        ids = [add_owner(setup, tenant).id, add_owner(setup, tenant).id]
        tenant_id = tenant.id

    both_counted = threading.Barrier(2, timeout=10)
    outcomes: list[str] = []

    def demote(membership_id: int) -> None:
        with Session(engine) as db:
            m = db.get(Membership, membership_id)
            try:
                with owner_guard(db, tenant_id):
                    both_counted.wait()  # each has counted two Owners before either writes
                    roles.assign(m, roles.builtin(db, "admin"))
                db.commit()
                outcomes.append("ok")
            except HTTPException as e:
                db.rollback()
                outcomes.append("refused" if (e.status_code, e.detail) == (409, LAST_OWNER) else repr(e))

    threads = [threading.Thread(target=demote, args=(i,)) for i in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert sorted(outcomes) == ["ok", "refused"]
    with Session(engine) as check:
        assert active_owner_count(check, tenant_id) == 1
    engine.dispose()


# ------------------------------------------------------------------ the invite an accept link is for


@pytest.mark.parametrize("state", ["waiting", "accepted", "switched_off", "organisation_off", "account_off",
                                   "other_organisation", "no_organisation", "not_a_number"])
def test_pending_membership_is_the_waiting_invite_the_link_names(db, tenant, bluebay, state):
    ana = make_member(db, tenant, "ana@harbourline.test", MemberRole.staff, accepted=state == "accepted",
                      is_active=state != "switched_off")
    target = {"other_organisation": str(bluebay.id), "no_organisation": None, "not_a_number": "1 OR 1=1"}.get(
        state, str(tenant.id))
    if state == "organisation_off":
        tenant.is_active = False
    if state == "account_off":
        ana.is_active = False
    db.commit()
    found = pending_membership(db, ana, target)
    assert (found is not None) == (state == "waiting")
    if found is not None:
        assert (found.user_id, found.tenant_id) == (ana.id, tenant.id)
