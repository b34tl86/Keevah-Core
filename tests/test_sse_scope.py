"""The live calls stream re-checks access on a clock, busy or not, and ends when the person's scope changes."""
import asyncio

from sqlalchemy import select

from backend.models import Membership
from backend.routers.dashboard import scope_checker, sse_events
from backend.services.auth_service import create_access_token
from backend.services.live_calls import LiveCallRegistry
from backend.services.session_service import start_session


def token_for(db, user) -> str:
    session = start_session(db, user)
    db.commit()
    return create_access_token({"sub": str(user.id), "ver": user.session_version, "sid": session.id})


def membership(db, user) -> Membership:
    db.expire_all()
    return db.scalars(select(Membership).where(Membership.user_id == user.id)).one()


async def test_a_busy_stream_is_rechecked():
    """An update every 0.01 s never lets the 0.05 s keepalive time out, yet access is still checked."""
    reg = LiveCallRegistry()
    checks = 0

    async def never_disconnected() -> bool:
        return False

    async def still_authorized() -> bool:
        nonlocal checks
        checks += 1
        return True

    async def busy() -> None:
        for i in range(40):
            reg.upsert("u-1", 1, status=f"step {i}")
            await asyncio.sleep(0.01)

    stream = sse_events(reg, 1, never_disconnected, keepalive_seconds=0.05, still_authorized=still_authorized)
    await anext(stream)  # the snapshot
    feeder = asyncio.create_task(busy())
    seen = []
    try:
        async with asyncio.timeout(0.3):
            while checks == 0:
                seen.append(await anext(stream))
    finally:
        feeder.cancel()
        await stream.aclose()
    assert checks >= 1 and all(not s.startswith(":") for s in seen)  # no keepalive was needed for the check


async def test_revoking_access_ends_the_stream(app, db, staff, tenant):
    check = scope_checker(app, token_for(db, staff), None, (tenant.id, None, True))
    assert await check() is True
    membership(db, staff).is_active = False
    db.commit()
    assert await check() is False


async def test_a_changed_department_list_ends_the_stream(app, db, staff_limited, tenant):
    check = scope_checker(app, token_for(db, staff_limited), None, (tenant.id, frozenset({"support"}), True))
    assert await check() is True
    membership(db, staff_limited).departments = ["billing"]
    db.commit()
    assert await check() is False


async def test_the_stream_names_its_organisation(app, db, two_org_person, bluebay):
    """Someone in two organisations opens the stream for the one named; another one's key no longer matches."""
    token = token_for(db, two_org_person)
    assert await scope_checker(app, token, bluebay.id, (bluebay.id, None, True))() is True
    assert await scope_checker(app, token, None, (bluebay.id, None, True))() is False  # must choose: 422
