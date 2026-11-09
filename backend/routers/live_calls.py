"""Staff acting on a call in progress from the dashboard: send it to the fallback extension (issue #16).

The call is rung through first: the caller is connected only once someone answers, and otherwise stays with the
receptionist, who offers to take a message. One person at a time; the organisation must have it switched on.
"""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session


from backend.dependencies import get_db, org_scope
from backend.middleware.rate_limit import limiter
from backend.models import Tenant
from backend.permissions import Cap
from backend.services import audit_service, telephony_control
from backend.services.live_calls import registry
from backend.services.scope import OrgScope

router = APIRouter(prefix="/api/live-calls", tags=["live-calls"])

TAKE_OVER_LIMIT = "20/minute"
CALL_ENDED = "This call has ended."
# The telephony service's answers, in the dashboard's words. put_through and no_answer are results, not errors.
FAILURES = {
    "busy": (status.HTTP_409_CONFLICT,
             "Keeva is already putting this call through, or it's ending. Try again in a moment."),
    "unavailable": (status.HTTP_409_CONFLICT,
                    "This line can't put calls through from the dashboard. Check the organisation's phone system "
                    "settings."),
    "not_found": (status.HTTP_404_NOT_FOUND, CALL_ENDED),
    "ended": (status.HTTP_404_NOT_FOUND, CALL_ENDED),
    "unreachable": (status.HTTP_503_SERVICE_UNAVAILABLE,
                    "Couldn't reach the telephony service, so the call wasn't moved. Check System health."),
}
FAILED = (status.HTTP_502_BAD_GATEWAY, "The call couldn't be put through. Keeva is still with the caller.")


def _who(scope: OrgScope) -> str:
    user = scope.user
    return " ".join((user.full_name or user.email or "A colleague").split())[:80]


@router.post("/{call_uuid}/transfer-fallback")
@limiter.limit(TAKE_OVER_LIMIT)
async def transfer_to_fallback(
    call_uuid: str, request: Request, db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_TAKE_OVER, allow_platform=True)),
):
    """Send this call in progress to the organisation's fallback extension. {"result": "put_through"} once someone
    answered and the caller is with them; {"result": "no_answer"} when nobody did (Keeva carries on)."""
    live = next((c for c in registry.active(scope.tenant_id, scope.departments) if c["call_uuid"] == call_uuid), None)
    if live is None:  # ended, or another organisation's: the same answer
        raise HTTPException(status.HTTP_404_NOT_FOUND, CALL_ENDED)
    tenant = db.get(Tenant, live["tenant_id"])
    if tenant is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, CALL_ENDED)
    if not tenant.allow_live_transfer:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Sending live calls to the fallback is off for this organisation. An admin can turn it on "
                            "in Settings → Departments.")
    extension = (tenant.ai_fallback_extension or "").strip()
    if not extension:
        raise HTTPException(status.HTTP_409_CONFLICT, "This organisation has no fallback extension set.")
    who = _who(scope)
    _call, holder = registry.claim(call_uuid, who)
    if _call is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, CALL_ENDED)
    if holder:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{holder} is already putting this call through.")

    result = await telephony_control.put_through(call_uuid, extension, by=who, reason="fallback",
                                                 ring_seconds=tenant.ring_seconds or 25)
    if result != "put_through":
        registry.release(call_uuid)
    audit_service.record(
        db, "live_call.transferred_to_fallback", actor=scope.user, request=request, tenant_id=tenant.id,
        outcome="success" if result == "put_through" else "failure", target_type="call", target_id=call_uuid,
        details={"extension": extension, "result": result})
    db.commit()
    if result in ("put_through", "no_answer"):
        return {"result": result, "extension": extension}
    code, message = FAILURES.get(result, FAILED)
    raise HTTPException(code, message)
