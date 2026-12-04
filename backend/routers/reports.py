"""Ready-made reports (#49): the catalogue, running one, and downloading it.

reports.view opens them and reports.export downloads them; the organisation comes from ?tenant_id= through
org_scope, never from the body, and a department-limited person is offered, and shown, only their own departments.
"""
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from limits import parse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import get_db, org_scope
from backend.middleware.rate_limit import limit_per_user
from backend.permissions import Cap
from backend.schemas.reports import (
    ExportOut,
    ExportRequest,
    FieldInfo,
    ReportCatalog,
    ReportFilters,
    ReportInfo,
    ReportRequest,
    ReportResult,
)
from backend.services import audit_service
from backend.schemas.report_builder import CustomDefinition
from backend.services.reports import exporters, exports, registry, render
from backend.services.reports.audit import audit_definition, scoped_audit_filters
from backend.services.reports.fields import FIELDS, allowed
from backend.services.reports.registry import REPORT_NOT_FOUND, REPORTS, ReportDef, report_def
from backend.services.reports.render import report_context, tenants_in_view
from backend.services.scope import OrgScope

router = APIRouter(prefix="/api/reports", tags=["reports"])

VIEW = org_scope(Cap.REPORTS_VIEW, allow_platform=True)
EXPORT = org_scope(Cap.REPORTS_VIEW, Cap.REPORTS_EXPORT, allow_platform=True)
LISTED = org_scope(Cap.REPORTS_VIEW)  # one organisation always: there is no all-organisations Downloads view
DOWNLOAD = org_scope(Cap.REPORTS_VIEW, Cap.REPORTS_EXPORT)
RUN_LIMIT = "30/minute"  # per person, see limit_per_user
EXPORT_LIMIT = "10/minute"
_RUN = parse(RUN_LIMIT)
POLL_LIMIT = "60/minute"  # the Downloads list, per person; the address has its own bucket (rate_limit)
_EXPORT = parse(EXPORT_LIMIT)
_POLL = parse(POLL_LIMIT)


def _report(key: str, scope: OrgScope) -> ReportDef:
    """The report, if it exists and this person may run it; otherwise 404, as if it didn't exist."""
    report = report_def(key)
    if report is None or not registry.runnable(report, scope):
        raise HTTPException(status.HTTP_404_NOT_FOUND, REPORT_NOT_FOUND)
    return report


def _checked(report: ReportDef, filters: ReportFilters, scope: OrgScope, *, queued: bool = False,
             definition: CustomDefinition | None = None) -> ReportFilters:
    try:
        return registry.check(report, filters, scope, queued=queued, definition=definition)
    except registry.Refused as refused:
        raise HTTPException(refused.status, refused.detail) from None


@router.get("", response_model=ReportCatalog)
def catalog(db: Session = Depends(get_db), scope: OrgScope = Depends(VIEW)) -> ReportCatalog:
    tenants = tenants_in_view(db, scope)
    return ReportCatalog(
        reports=[ReportInfo(key=r.key, title=r.title, description=r.description) for r in REPORTS.values()
                 if registry.runnable(r, scope)],
        departments=render.department_options(tenants, scope),
        people=render.people(tenants, scope),
        can_export=scope.can(Cap.REPORTS_EXPORT),
        fields=[FieldInfo(key=f.key, label=f.label, kind=f.kind, sortable=f.sortable, aggregate=f.aggregate,
                          encrypted=f.encrypted) for f in FIELDS.values() if allowed(f, scope)],
    )


# Declared before any `GET /{...}` route (there is none today), so "exports" is never read as a report key.
@router.get("/exports", response_model=list[ExportOut])
def list_exports(db: Session = Depends(get_db), scope: OrgScope = Depends(LISTED)) -> list[ExportOut]:
    """The person's own newest downloads in this organisation."""
    limit_per_user(_POLL, "report-status", scope.user.id)
    now = utcnow()
    return [exports.export_out(e, now) for e in exports.list_own(db, scope)]


@router.get("/exports/{export_id}/download")
def download_export(export_id: str, request: Request, db: Session = Depends(get_db),
                    scope: OrgScope = Depends(DOWNLOAD)) -> FileResponse:
    """A prepared file, only for the person who asked. Access is re-checked now; the file's path is the stored one."""
    export = exports.own_export(db, scope, export_id)
    path = exports.ready_file(db, scope, export, request=request)
    media_type = render.FORMATS[export.fmt][0]
    name = render.file_name(export.report_key, export.created_at, export.fmt)
    seen = {}
    if export.report_key == "caller_history":  # the caller's ref (F29); never served without it
        try:
            asked = ReportRequest.model_validate_json(export.request_json)
        except ValidationError:  # stored by an older version that no longer reads
            raise HTTPException(status.HTTP_410_GONE, exports.EXPIRED_MESSAGE) from None
        seen = registry.view_details(report_def("caller_history"), asked.filters, scope)
    audit_service.record_in(db, scope, "reports.export_downloaded", request=request, target_type="report_export",
                            target_id=export.public_id,
                            details={"report": export.report_key, "format": export.fmt, "rows": export.rows, **seen})
    db.commit()
    return FileResponse(path, media_type=media_type, filename=name,
                        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})

@router.post("/{key}", response_model=ReportResult)
def run_report(key: str, body: ReportRequest, request: Request, db: Session = Depends(get_db),
               scope: OrgScope = Depends(VIEW)) -> ReportResult:
    report = _report(key, scope)
    limit_per_user(_RUN, "report-run", scope.user.id)
    asked = body.model_copy(update={"filters": _checked(report, body.filters, scope, definition=body.definition)})
    ctx = report_context(db, scope, for_export=False)
    if registry.waits(db, report, asked.filters, asked.definition):
        return registry.preparing(report, asked.filters, scope, ctx)
    result = report.build(db, scope, asked, ctx)
    registry.audit_view(db, scope, report, asked.filters, result, request, ctx, asked.definition)
    return result


@router.post("/{key}/export")
def export_report(key: str, body: ExportRequest, request: Request, db: Session = Depends(get_db),
                  scope: OrgScope = Depends(EXPORT)) -> Response:
    """The report as a file. Downloads take customer data out of the system, so each is audited."""
    report = _report(key, scope)
    limit_per_user(_EXPORT, "report-export", scope.user.id)
    filters = _checked(report, body.filters, scope, definition=body.definition)
    if registry.waits(db, report, filters, body.definition):
        raise HTTPException(status.HTTP_409_CONFLICT, registry.PREPARING)
    report_request = ReportRequest(filters=filters, sort=body.sort, desc=body.desc, definition=body.definition)
    return export_response(db, scope, request, key, report_request, body.format)


def export_response(db: Session, scope: OrgScope, request: Request, key: str, report_request: ReportRequest,
                    fmt: str, *, template_id: int | None = None) -> Response:
    """Answer a download: a file at once when it is small, otherwise a background job and a 202. The one place that
    decides, for the ready-made and the template routes alike. The file name is the report's key and the time, never
    anything a person typed. The caller counts the rate limit hit, so each route counts one."""
    filters, definition = report_request.filters, report_request.definition
    report = report_def(key)
    ctx = report_context(db, scope, for_export=True)
    count = render.count_rows(db, scope, report, report_request, ctx)
    if scope.tenant is None:  # the all-organisations view never creates a job (S4)
        if count > exports.ALL_ORGANISATIONS_MAX:
            # A custom summary streams its groups but counts calls, as a summary report does
            of_rows = report.stream is not None and (definition is None or definition.layout == "table")
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, exports.CHOOSE_ONE_ORGANISATION
                                if of_rows else exports.CHOOSE_ONE_ORGANISATION_CALLS)
    elif count >= exports.BACKGROUND_FROM:
        _checked(report, filters, scope, queued=True, definition=definition)  # a job never takes a number list
        job = exports.request_export(db, scope, key, report_request, ctx, fmt, count, request=request,
                                     template_id=template_id)
        return JSONResponse(exports.export_out(job, utcnow()).model_dump(mode="json"),
                            status_code=status.HTTP_202_ACCEPTED)
    result = report.build(db, scope, report_request, ctx)
    media_type, write = render.FORMATS[fmt]
    content = write(result)  # a CSV streams from the result after the response starts
    rows = len(result.tables[0].rows) if result.tables else 0
    if fmt == "pdf":
        rows = min(rows, exporters.PDF_ROW_LIMIT)
    audit_service.record_in(db, scope, "reports.exported", request=request, details={
        "report": key, "format": fmt, "rows": rows, "filters": scoped_audit_filters(filters, scope, ctx),
        **registry.view_details(report, filters, scope),
        **({"template": template_id} if template_id is not None else {}),
        **({"definition": audit_definition(definition)} if definition is not None else {})})
    db.commit()
    headers = {"Content-Disposition":
               f'attachment; filename="{render.file_name(key, utcnow(), fmt)}"'}
    if fmt == "csv":
        return StreamingResponse(content, media_type=media_type, headers=headers)
    return Response(content, media_type=media_type, headers=headers)
