"""Usage per organisation: people with usage.view see their organisation's calls and minutes; operators see every
organisation and an AI cost estimate."""
from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from backend.dependencies import get_db, org_scope, platform_operator
from backend.models import User
from backend.permissions import Cap
from backend.services import ai_cost, audit_service, usage
from backend.services.csv_export import csv_lines, csv_safe
from backend.services.scope import OrgScope

router = APIRouter(tags=["usage"])
MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"


@router.get("/api/usage")
def organisation_usage(
    db: Session = Depends(get_db), scope: OrgScope = Depends(org_scope(Cap.USAGE_VIEW)),
):
    """Calls and minutes for the last 12 months, for the organisation named (operators must name one)."""
    return {"months": [asdict(m) for m in usage.monthly(db, scope.tenant_id)]}


@router.get("/api/system/usage")
def system_usage(
    request: Request, month: Annotated[str | None, Query(pattern=MONTH_PATTERN)] = None,
    format: Annotated[str, Query(pattern="^(json|csv)$")] = "json",
    db: Session = Depends(get_db), user: User = Depends(platform_operator),
):
    month = month or ai_cost.current_month()
    rates = ai_cost.get_rates(db)
    period = ai_cost.rate_for(rates, month)
    rows = usage.by_organisation(db, month)
    costs = [r.estimated_cost for r in rows if r.estimated_cost is not None]
    if format == "csv":
        audit_service.record(db, "usage.exported", actor=user, actor_role="super_admin", request=request,
                             tenant_id=None,
                             details={"month": month})
        db.commit()
        header = ["Organisation", "Calls", "Minutes", f"Estimated AI cost ({rates.currency})"]
        body = [[csv_safe(r.name), r.calls, r.minutes, "" if r.estimated_cost is None else r.estimated_cost]
                for r in rows]
        return StreamingResponse(csv_lines(header, body), media_type="text/csv; charset=utf-8",
                                 headers={"Content-Disposition": f'attachment; filename="usage-{month}.csv"'})
    return {
        "month": month, "currency": rates.currency,
        "rate": None if period is None else {"per_minute": period.per_minute, "per_call": period.per_call},
        "rows": [asdict(r) for r in rows],
        "totals": {"calls": sum(r.calls for r in rows), "minutes": sum(r.minutes for r in rows),
                   "estimated_cost": round(sum(costs), 2) if costs else None},
    }


@router.get("/api/system/ai-cost-rates", response_model=ai_cost.CostRates)
def read_rates(db: Session = Depends(get_db), _user: User = Depends(platform_operator)):
    return ai_cost.get_rates(db)


@router.put("/api/system/ai-cost-rates", response_model=ai_cost.CostRates)
def update_rates(
    body: ai_cost.CostRatesUpdate, request: Request,
    db: Session = Depends(get_db), user: User = Depends(platform_operator),
):
    """From this month on; earlier months keep the rate they had."""
    before = ai_cost.get_rates(db)
    rates = ai_cost.save_rates(db, body.currency, body.per_minute, body.per_call, user)
    audit_service.record(db, "ai_cost_rates.changed", actor=user, actor_role="super_admin", request=request,
                         tenant_id=None, details={
        "before": before.model_dump(), "after": rates.model_dump()})
    db.commit()
    return rates
