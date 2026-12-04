"""Building a report outside the router: its context, the viewer's choices, the download formats, and counting the
rows a download would read. The router's routes and, later, the background download jobs both build on this."""
import dataclasses
import io
import os
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.models import ReportTemplate, Tenant, User
from backend.permissions import Cap
from backend.schemas.reports import (
    DepartmentOption,
    ReportFilters,
    ReportRequest,
    ReportResult,
)
from backend.services import local_time
from backend.services.reports import custom, exporters, registry
from backend.services.reports.filters import (
    NO_DEPARTMENT,
    department_keys,
    department_label,
    report_query,
    resolve_period,
    scoped_filters,
    tenants_in_view,
)
from backend.services.reports.refusals import CustomRefused
from backend.services.reports.registry import ReportContext, ReportDef, report_def
from backend.services.scope import OrgScope, resolve_scope

__all__ = ["ALL_ORGANISATIONS", "FORMATS", "AccessChanged", "RenderOutcome", "RenderSpec", "count_rows",
           "department_options", "file_name", "load_scope", "people", "people_departments", "render_in",
           "render_to_file", "report_context", "row_cap_for", "scoped", "tenants_in_view"]

ALL_ORGANISATIONS = "All organisations"
FORMATS: dict[str, tuple[str, Callable[[ReportResult], bytes | Iterator[str]]]] = {
    "pdf": ("application/pdf", exporters.to_pdf),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", exporters.to_xlsx),
    "csv": ("text/csv; charset=utf-8", exporters.to_csv),
}


def file_name(report_key: str, at: datetime, fmt: str) -> str:
    """A download's name: the report's key and the time, never anything a person typed."""
    return f'{report_key.replace("_", "-")}-{at:%Y%m%d-%H%M%S}.{fmt}'


def _zone_name(tenants: list[Tenant], scope: OrgScope) -> str:
    """The zone the organisations all share, else the viewer's own (an operator's, from My account, or UTC)."""
    zones = {t.time_zone or "UTC" for t in tenants}
    return zones.pop() if len(zones) == 1 else scope.zone.key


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
    zone_name = _zone_name(tenants, scope)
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
    return db.scalar(report_query(scope, f, period.start, period.end, [func.count()], zone=ctx.time_zone)) or 0


# --- building a file with no request (background downloads)
@dataclasses.dataclass(frozen=True)
class RenderSpec:
    """Everything a worker needs to build one download: plain values only, so it crosses a process boundary."""
    tenant_id: int
    user_id: int
    membership_id: int | None
    report_key: str
    template_id: int | None
    request_json: str
    fmt: Literal["pdf", "xlsx", "csv"]
    row_cap: int
    epoch: int
    mask_forced: bool
    fingerprint: str  # the row's, from the request: the access the file is later checked against
    needs_export: bool = True  # Project 3 sets False for a link-only recipient's row count, whose file is never sent


@dataclasses.dataclass(frozen=True)
class RenderOutcome:
    rows: int
    truncated: bool
    caller_ref: str | None = None  # a Caller history's caller, for the lines about the file (never the number)


class AccessChanged(Exception):
    """The requester's access (or the template) is no longer what the download was asked in: it is refused, never widened."""


def row_cap_for(fmt: str) -> int:
    return exporters.PDF_ROW_LIMIT if fmt == "pdf" else exporters.EXPORT_ROW_LIMIT


def load_scope(db: Session, *, tenant_id: int, user_id: int, membership_id: int | None,
               needs_export: bool = True) -> OrgScope:
    """The requester's access now (S2), or AccessChanged."""
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise AccessChanged("The account is no longer active")
    tenant = db.get(Tenant, tenant_id)
    if tenant is None or not tenant.is_active:
        raise AccessChanged("The organisation is no longer active")
    try:
        scope = resolve_scope(db, user, tenant_id)
    except HTTPException:
        raise AccessChanged("The account no longer has access to the organisation") from None
    if scope.membership_id != membership_id:
        raise AccessChanged("The membership has changed")
    if not scope.can(Cap.REPORTS_VIEW) or (needs_export and not scope.can(Cap.REPORTS_EXPORT)):
        raise AccessChanged("The account can no longer download this report")
    return scope


def _request_for(db: Session, scope: OrgScope, spec: RenderSpec) -> tuple[ReportDef, ReportRequest]:
    saved = ReportRequest.model_validate_json(spec.request_json)
    report = report_def(spec.report_key)
    if spec.template_id is None:
        req = saved
    else:
        # Imported here: templates builds on the report registry and filters, as render does (no cycle today; kept local)
        from backend.services.reports import templates

        template = db.get(ReportTemplate, spec.template_id)
        # A different report means the id was reused by a newer template: refused, as a gone one is
        if template is None or template.report_key != spec.report_key or not templates.is_visible(scope, template):
            raise AccessChanged("The template is gone or no longer shared with you")  # never falls back to the saved request
        # a TemplateRefused propagates with its .detail: the job fails, it is never widened (Q9)
        req = templates.template_request(db, scope, template, 1, saved.sort, saved.desc)
        if saved.filters.range == "custom":  # the days pinned when it was asked for, never the day it runs (decision 2)
            req = req.model_copy(update={"filters": req.filters.model_copy(update={
                "range": "custom", "date_from": saved.filters.date_from, "date_to": saved.filters.date_to})})
    req = req.model_copy(update={"filters": scoped(req.filters, scope)})
    if spec.mask_forced:  # before building, so resolve_sort sees it
        req = req.model_copy(update={"filters": req.filters.model_copy(update={"mask_numbers": True})})
    return report, req


def _open_part(part: Path):
    # Opened once, here, so no writer follows a link or takes the umask's mode (as backup.runner._keep_for_download)
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    return os.fdopen(fd, "wb")


def render_in(db: Session, spec: RenderSpec, out_path: Path) -> RenderOutcome:
    """Build the download at `out_path` in the requester's access now. Nothing is written before the access checks."""
    # Imported here: exports imports render (Task 6), so a module-level import would be a cycle.
    from backend.services.reports.exports import scope_fingerprint

    scope = load_scope(db, tenant_id=spec.tenant_id, user_id=spec.user_id, membership_id=spec.membership_id,
                       needs_export=spec.needs_export)
    if scope_fingerprint(scope) != spec.fingerprint:
        raise AccessChanged("The access changed after the download was asked for")
    report = report_def(spec.report_key)
    if report is None or not registry.runnable(report, scope):  # S2: the same rules as the screen, every time
        raise AccessChanged("The account can no longer run this report")
    report, req = _request_for(db, scope, spec)
    try:
        filters = registry.check(report, req.filters, scope, definition=req.definition)
        req = req.model_copy(update={"filters": filters})
    except CustomRefused:
        raise  # its own words (the worker fails the job with them); picklable, so it crosses the pool
    except registry.Refused:
        raise AccessChanged("The report can no longer run as it was asked for") from None
    row_cap = spec.row_cap
    if req.definition is not None:  # a table that decrypts each row stops sooner, and its note names that cap
        row_cap = min(row_cap, custom.custom_row_cap(req.definition, scope) or row_cap)
    streamed = report.stream is not None
    ctx = dataclasses.replace(report_context(db, scope, for_export=True), row_cap=row_cap, streamed=streamed)
    result = report.build(db, scope, req, ctx)
    source: Iterable[list[dict | exporters.Line]] | None = report.stream(db, scope, req, ctx) if streamed else None
    rows = 0 if streamed or not result.tables else len(result.tables[0].rows)

    def counted() -> Iterator[list[dict | exporters.Line]]:
        nonlocal rows
        for chunk in source:  # only rows count: never a group's heading or subtotal
            rows += sum(1 for item in chunk if isinstance(item, dict) or item[0] == "row")
            yield chunk

    chunks = counted() if streamed else None  # None: the table's own lines, its groups included

    part = out_path.with_name(out_path.name + ".part")
    try:
        with _open_part(part) as raw:
            if spec.fmt == "csv":
                text = io.TextIOWrapper(raw, encoding="utf-8", newline="")
                exporters.write_csv(result, text, chunks, row_cap)
                text.flush()
                text.detach()  # raw is closed by its own with
            elif spec.fmt == "xlsx":
                exporters.write_xlsx(result, raw, chunks, row_cap)
            else:
                if chunks is not None and result.tables:  # at most the PDF cap, because of row_cap
                    result = result.model_copy(update={"tables": [
                        exporters.lines_to_table(result.tables[0], chunks), *result.tables[1:]]})
                raw.write(exporters.to_pdf(result, row_cap))
        os.replace(part, out_path)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return RenderOutcome(rows=rows, truncated=result.truncated,
                         caller_ref=registry.view_details(report, req.filters, scope).get("caller_ref"))


def render_to_file(spec: RenderSpec, out_path: Path) -> RenderOutcome:
    """What the child process runs: its own session, so nothing is shared with the worker."""
    with SessionLocal() as db:
        return render_in(db, spec, out_path)
