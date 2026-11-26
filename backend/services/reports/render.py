"""Building a report outside the router: its context, the viewer's choices, the download formats, and counting the
rows a download would read. The router's routes and, later, the background download jobs both build on this."""
from collections.abc import Callable, Iterator
from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.models import Tenant
from backend.schemas.reports import (
    DepartmentOption,
    ReportFilters,
    ReportRequest,
    ReportResult,
)
from backend.services import local_time
from backend.services.reports import exporters
from backend.services.reports.filters import (
    NO_DEPARTMENT,
    department_keys,
    department_label,
    report_query,
    resolve_period,
    scoped_filters,
    tenants_in_view,
)
from backend.services.reports.registry import ReportContext, ReportDef
from backend.services.scope import OrgScope

__all__ = ["ALL_ORGANISATIONS", "FORMATS", "count_rows", "department_options", "file_name", "people",
           "people_departments", "report_context", "scoped", "tenants_in_view"]

ALL_ORGANISATIONS = "All organisations"
FORMATS: dict[str, tuple[str, Callable[[ReportResult], bytes | Iterator[str]]]] = {
    "pdf": ("application/pdf", exporters.to_pdf),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", exporters.to_xlsx),
    "csv": ("text/csv; charset=utf-8", exporters.to_csv),
}


def file_name(report_key: str, at: datetime, fmt: str) -> str:
    """A download's name: the report's key and the time, never anything a person typed."""
    return f'{report_key.replace("_", "-")}-{at:%Y%m%d-%H%M%S}.{fmt}'


def _zone_name(tenants: list[Tenant]) -> str:
    """The zone the organisations all share, else UTC. Never scope.zone, which is UTC for operators."""
    zones = {t.time_zone or "UTC" for t in tenants}
    return zones.pop() if len(zones) == 1 else "UTC"


def _department_labels(tenants: list[Tenant]) -> dict[str, str]:
    keys = department_keys(tenants) | {NO_DEPARTMENT}
    return {key: department_label(key) for key in keys}


def department_options(tenants: list[Tenant], scope: OrgScope) -> list[DepartmentOption]:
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


def people_departments(tenants: list[Tenant], scope: OrgScope) -> dict[str, str | None]:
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


def people(tenants: list[Tenant], scope: OrgScope) -> list[str]:
    """The staff directory's names; a department-limited person gets only their departments' people."""
    names = [name for name, department in people_departments(tenants, scope).items()
             if scope.departments is None or department in scope.departments]
    return sorted(names, key=str.casefold)


def scoped(filters: ReportFilters, scope: OrgScope) -> ReportFilters:
    """The organisation is the scope's, whatever the body names. Only that: scoped_filters narrows the rest."""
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
        departments=tuple(o.key for o in department_options(tenants, scope) if o.key != NO_DEPARTMENT),
        organisation_count=None if not scope.is_operator else len(tenants),
        for_export=for_export,
        people_departments=people_departments(tenants, scope),
    )


def count_rows(db: Session, scope: OrgScope, report: ReportDef, req: ReportRequest, ctx: ReportContext) -> int:
    """The rows of the report's long table a download would read: the report's own count when it has one, else every
    call the filters match, narrowed to the viewer's departments as the report's build narrows them."""
    if report.count is not None:
        return report.count(db, scope, req, ctx)
    f = scoped_filters(scoped(req.filters, scope), scope, ctx.people_departments)
    period = resolve_period(f, ctx.time_zone, ctx.today)
    return db.scalar(report_query(scope, f, period.start, period.end, [func.count()])) or 0
