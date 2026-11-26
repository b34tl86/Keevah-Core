"""Ready-made reports (#49): the catalogue, running one, and downloading it.

reports.view opens them and reports.export downloads them; the organisation comes from ?tenant_id= through
org_scope, never from the body, and a department-limited person is offered, and shown, only their own departments.
"""
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse
from limits import parse
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import get_db, org_scope
from backend.middleware.rate_limit import limit_per_user
from backend.models import Tenant
from backend.permissions import Cap
from backend.schemas.reports import (
    DepartmentOption,
    ExportRequest,
    ReportCatalog,
    ReportFilters,
    ReportInfo,
    ReportRequest,
    ReportResult,
)
from backend.services import audit_service, local_time
from backend.services.reports import exporters
from backend.services.reports.audit import audit_filters
from backend.services.reports.filters import (
    NO_DEPARTMENT,
    department_keys,
    department_label,
    scoped_filters,
    tenants_in_view,
)
from backend.services.reports.registry import REPORTS, ReportContext, ReportDef
from backend.services.scope import OrgScope

router = APIRouter(prefix="/api/reports", tags=["reports"])

VIEW = org_scope(Cap.REPORTS_VIEW, allow_platform=True)
EXPORT = org_scope(Cap.REPORTS_VIEW, Cap.REPORTS_EXPORT, allow_platform=True)
RUN_LIMIT = "30/minute"  # per person, see limit_per_user
EXPORT_LIMIT = "10/minute"
_RUN = parse(RUN_LIMIT)
_EXPORT = parse(EXPORT_LIMIT)
FORMATS = {
    "pdf": ("application/pdf", exporters.to_pdf),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", exporters.to_xlsx),
    "csv": ("text/csv; charset=utf-8", exporters.to_csv),
}
REPORT_NOT_FOUND = "Report not found"
ALL_ORGANISATIONS = "All organisations"


def _zone_name(tenants: list[Tenant]) -> str:
    """The zone the organisations all share, else UTC. Never scope.zone, which is UTC for operators."""
    zones = {t.time_zone or "UTC" for t in tenants}
    return zones.pop() if len(zones) == 1 else "UTC"


def _department_labels(tenants: list[Tenant]) -> dict[str, str]:
    keys = department_keys(tenants) | {NO_DEPARTMENT}
    return {key: department_label(key) for key in keys}


def _department_options(tenants: list[Tenant], scope: OrgScope) -> list[DepartmentOption]:
    """The departments the viewer may choose from, by label; "No department" last, and only for someone who sees
    every department."""
    keys = department_keys(tenants)
    if scope.departments is not None:
        keys &= scope.departments
    keys.discard(NO_DEPARTMENT)
    options = [DepartmentOption(key=k, label=department_label(k)) for k in keys]
    options.sort(key=lambda o: (o.label.casefold(), o.key))
    if scope.departments is None:
        options.append(DepartmentOption(key=NO_DEPARTMENT, label=department_label(NO_DEPARTMENT)))
    return options


def _people_departments(tenants: list[Tenant], scope: OrgScope) -> dict[str, str | None]:
    """Each staff name in view to its department. For a name listed more than once, the first entry in the viewer's
    departments wins, else the first listed (this matters only for a limited viewer, who sees one organisation)."""
    found: dict[str, str | None] = {}
    for t in tenants:
        for person in t.staff_directory or []:
            name = person.get("name")
            if not name:
                continue
            department = person.get("department")
            if name not in found or (scope.departments is not None and found[name] not in scope.departments
                                     and department in scope.departments):
                found[name] = department
    return found


def _people(tenants: list[Tenant], scope: OrgScope) -> list[str]:
    """The staff directory's names; a department-limited person gets only their departments' people."""
    names = [name for name, department in _people_departments(tenants, scope).items()
             if scope.departments is None or department in scope.departments]
    return sorted(names, key=str.casefold)


def _report(key: str) -> ReportDef:
    report = REPORTS.get(key)
    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, REPORT_NOT_FOUND)
    return report


def _scoped(filters: ReportFilters, scope: OrgScope) -> ReportFilters:
    """The organisation is the scope's, whatever the body names."""
    return filters.model_copy(update={"tenant_id": scope.tenant_id})


def report_context(db: Session, scope: OrgScope, *, for_export: bool) -> ReportContext:
    tenants = tenants_in_view(db, scope)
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
        people_departments=_people_departments(tenants, scope),
    )


@router.get("", response_model=ReportCatalog)
def catalog(db: Session = Depends(get_db), scope: OrgScope = Depends(VIEW)) -> ReportCatalog:
    tenants = tenants_in_view(db, scope)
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
    limit_per_user(_RUN, "report-run", scope.user.id)
    request = body.model_copy(update={"filters": _scoped(body.filters, scope)})
    return report.build(db, scope, request, report_context(db, scope, for_export=False))


@router.post("/{key}/export")
def export_report(key: str, body: ExportRequest, request: Request, db: Session = Depends(get_db),
                  scope: OrgScope = Depends(EXPORT)) -> Response:
    """The report as a file. Downloads take customer data out of the system, so each is audited."""
    _report(key)
    limit_per_user(_EXPORT, "report-export", scope.user.id)
    report_request = ReportRequest(filters=_scoped(body.filters, scope), sort=body.sort, desc=body.desc)
    return export_response(db, scope, request, key, report_request, body.format)


def export_response(db: Session, scope: OrgScope, request: Request, key: str, report_request: ReportRequest,
                    fmt: str, *, audit_extra: dict | None = None) -> Response:
    """Build, render, audit and answer a download. The file name is the report's key and the time, never anything a
    person typed. The caller counts the rate limit hit, so each route counts one."""
    filters = report_request.filters
    ctx = report_context(db, scope, for_export=True)
    result = REPORTS[key].build(db, scope, report_request, ctx)
    media_type, render = FORMATS[fmt]
    content = render(result)  # a CSV streams from the result after the response starts
    rows = len(result.tables[0].rows) if result.tables else 0
    if fmt == "pdf":
        rows = min(rows, exporters.PDF_ROW_LIMIT)
    audit_service.record_in(db, scope, "reports.exported", request=request, details={
        "report": key, "format": fmt, "rows": rows, "filters": audit_filters(
            scoped_filters(filters, scope, ctx.people_departments),
            known_people=frozenset(ctx.people_departments),
            known_departments=frozenset(ctx.department_labels) | {NO_DEPARTMENT}), **(audit_extra or {})})
    db.commit()
    headers = {"Content-Disposition":
               f'attachment; filename="{key.replace("_", "-")}-{utcnow():%Y%m%d-%H%M%S}.{fmt}"'}
    if fmt == "csv":
        return StreamingResponse(content, media_type=media_type, headers=headers)
    return Response(content, media_type=media_type, headers=headers)
