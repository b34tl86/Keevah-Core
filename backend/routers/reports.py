"""Ready-made reports (#49): the catalogue and running one.

reports.view opens them; the organisation comes from ?tenant_id= through org_scope, never from the body, and a
department-limited person is offered, and shown, only their own departments.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.dependencies import get_db, org_scope
from backend.models import Tenant
from backend.permissions import Cap
from backend.schemas.reports import (
    DepartmentOption,
    ReportCatalog,
    ReportFilters,
    ReportInfo,
    ReportRequest,
    ReportResult,
)
from backend.services import local_time
from backend.services.reports.filters import NO_DEPARTMENT, department_label
from backend.services.reports.registry import REPORTS, ReportContext, ReportDef
from backend.services.scope import OrgScope

router = APIRouter(prefix="/api/reports", tags=["reports"])

VIEW = org_scope(Cap.REPORTS_VIEW, allow_platform=True)
REPORT_NOT_FOUND = "Report not found"
ALL_ORGANISATIONS = "All organisations"


def _tenants_in_view(db: Session, scope: OrgScope) -> list[Tenant]:
    """The scope's organisation, or every one by name for an operator's all-organisations view."""
    if scope.tenant is None:
        return list(db.scalars(select(Tenant).order_by(Tenant.name)))
    return [scope.tenant]


def _zone_name(tenants: list[Tenant]) -> str:
    """The zone the organisations all share, else UTC. Never scope.zone, which is UTC for operators."""
    zones = {t.time_zone or "UTC" for t in tenants}
    return zones.pop() if len(zones) == 1 else "UTC"


def _department_keys(tenants: list[Tenant]) -> set[str]:
    return {key for t in tenants for key in (t.department_extensions or {})}


def _department_labels(tenants: list[Tenant]) -> dict[str, str]:
    keys = _department_keys(tenants) | {NO_DEPARTMENT}
    return {key: department_label(key) for key in keys}


def _department_options(tenants: list[Tenant], scope: OrgScope) -> list[DepartmentOption]:
    """The departments the viewer may choose from, by label; "No department" last, and only for someone who sees
    every department."""
    keys = _department_keys(tenants)
    if scope.departments is not None:
        keys &= scope.departments
    keys.discard(NO_DEPARTMENT)
    options = [DepartmentOption(key=k, label=department_label(k)) for k in keys]
    options.sort(key=lambda o: (o.label.casefold(), o.key))
    if scope.departments is None:
        options.append(DepartmentOption(key=NO_DEPARTMENT, label=department_label(NO_DEPARTMENT)))
    return options


def _people(tenants: list[Tenant], scope: OrgScope) -> list[str]:
    """The staff directory's names; a department-limited person gets only their departments' people."""
    names = {person.get("name") for t in tenants for person in (t.staff_directory or [])
             if scope.departments is None or person.get("department") in scope.departments}
    return sorted((n for n in names if n), key=str.casefold)


def _report(key: str) -> ReportDef:
    report = REPORTS.get(key)
    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, REPORT_NOT_FOUND)
    return report


def _scoped(filters: ReportFilters, scope: OrgScope) -> ReportFilters:
    """The organisation is the scope's, whatever the body names."""
    return filters.model_copy(update={"tenant_id": scope.tenant_id})


def _context(db: Session, scope: OrgScope, *, for_export: bool) -> ReportContext:
    tenants = _tenants_in_view(db, scope)
    zone_name = _zone_name(tenants)
    return ReportContext(
        organisation=scope.tenant.name if scope.tenant is not None else ALL_ORGANISATIONS,
        generated_by=scope.user.full_name or scope.user.email,
        time_zone=zone_name,
        today=local_time.today(local_time.zone(zone_name)),
        department_labels=_department_labels(tenants),
        departments=tuple(o.key for o in _department_options(tenants, scope) if o.key != NO_DEPARTMENT),
        organisation_count=None if not scope.is_operator else len(tenants),
        for_export=for_export,
    )


@router.get("", response_model=ReportCatalog)
def catalog(db: Session = Depends(get_db), scope: OrgScope = Depends(VIEW)) -> ReportCatalog:
    tenants = _tenants_in_view(db, scope)
    return ReportCatalog(
        reports=[ReportInfo(key=r.key, title=r.title, description=r.description) for r in REPORTS.values()],
        departments=_department_options(tenants, scope),
        people=_people(tenants, scope),
        can_export=scope.can(Cap.REPORTS_EXPORT),
    )


@router.post("/{key}", response_model=ReportResult)
def run_report(key: str, body: ReportRequest, db: Session = Depends(get_db),
               scope: OrgScope = Depends(VIEW)) -> ReportResult:
    report = _report(key)
    request = body.model_copy(update={"filters": _scoped(body.filters, scope)})
    return report.build(db, scope, request, _context(db, scope, for_export=False))
