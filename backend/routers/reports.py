"""Ready-made reports (#49): the catalogue, running one, and downloading it.

reports.view opens them and reports.export downloads them; the organisation comes from ?tenant_id= through
org_scope, never from the body, and a department-limited person is offered, and shown, only their own departments.
"""
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from limits import parse
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import get_db, org_scope
from backend.middleware.rate_limit import limit_per_user
from backend.permissions import Cap
from backend.schemas.reports import (
    ExportOut,
    ExportRequest,
    ReportCatalog,
    ReportInfo,
    ReportRequest,
    ReportResult,
)
from backend.services import audit_service
from backend.services.reports import exporters, exports, render
from backend.services.reports.audit import scoped_audit_filters
from backend.services.reports.registry import REPORTS, ReportDef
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
REPORT_NOT_FOUND = "Report not found"


def _report(key: str) -> ReportDef:
    report = REPORTS.get(key)
    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, REPORT_NOT_FOUND)
    return report


@router.get("", response_model=ReportCatalog)
def catalog(db: Session = Depends(get_db), scope: OrgScope = Depends(VIEW)) -> ReportCatalog:
    tenants = tenants_in_view(db, scope)
    return ReportCatalog(
        reports=[ReportInfo(key=r.key, title=r.title, description=r.description) for r in REPORTS.values()],
        departments=render.department_options(tenants, scope),
        people=render.people(tenants, scope),
        can_export=scope.can(Cap.REPORTS_EXPORT),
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
    audit_service.record_in(db, scope, "reports.export_downloaded", request=request, target_type="report_export",
                            target_id=export.public_id,
                            details={"report": export.report_key, "format": export.fmt, "rows": export.rows})
    db.commit()
    return FileResponse(path, media_type=media_type, filename=name,
                        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})

@router.post("/{key}", response_model=ReportResult)
def run_report(key: str, body: ReportRequest, db: Session = Depends(get_db),
               scope: OrgScope = Depends(VIEW)) -> ReportResult:
    report = _report(key)
    limit_per_user(_RUN, "report-run", scope.user.id)
    request = body.model_copy(update={"filters": render.scoped(body.filters, scope)})
    return report.build(db, scope, request, report_context(db, scope, for_export=False))


@router.post("/{key}/export")
def export_report(key: str, body: ExportRequest, request: Request, db: Session = Depends(get_db),
                  scope: OrgScope = Depends(EXPORT)) -> Response:
    """The report as a file. Downloads take customer data out of the system, so each is audited."""
    _report(key)
    limit_per_user(_EXPORT, "report-export", scope.user.id)
    report_request = ReportRequest(filters=render.scoped(body.filters, scope), sort=body.sort, desc=body.desc)
    return export_response(db, scope, request, key, report_request, body.format)


def export_response(db: Session, scope: OrgScope, request: Request, key: str, report_request: ReportRequest,
                    fmt: str, *, template_id: int | None = None) -> Response:
    """Answer a download: a file at once when it is small, otherwise a background job and a 202. The one place that
    decides, for the ready-made and the template routes alike. The file name is the report's key and the time, never
    anything a person typed. The caller counts the rate limit hit, so each route counts one."""
    filters = report_request.filters
    ctx = report_context(db, scope, for_export=True)
    count = render.count_rows(db, scope, REPORTS[key], report_request, ctx)
    if scope.tenant is None:  # the all-organisations view never creates a job (S4)
        if count > exports.ALL_ORGANISATIONS_MAX:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, exports.CHOOSE_ONE_ORGANISATION
                                if REPORTS[key].stream is not None else exports.CHOOSE_ONE_ORGANISATION_CALLS)
    elif count >= exports.BACKGROUND_FROM:
        job = exports.request_export(db, scope, key, report_request, ctx, fmt, count, request=request,
                                     template_id=template_id)
        return JSONResponse(exports.export_out(job, utcnow()).model_dump(mode="json"),
                            status_code=status.HTTP_202_ACCEPTED)
    result = REPORTS[key].build(db, scope, report_request, ctx)
    media_type, write = render.FORMATS[fmt]
    content = write(result)  # a CSV streams from the result after the response starts
    rows = len(result.tables[0].rows) if result.tables else 0
    if fmt == "pdf":
        rows = min(rows, exporters.PDF_ROW_LIMIT)
    audit_service.record_in(db, scope, "reports.exported", request=request, details={
        "report": key, "format": fmt, "rows": rows, "filters": scoped_audit_filters(filters, scope, ctx),
        **({"template": template_id} if template_id is not None else {})})
    db.commit()
    headers = {"Content-Disposition":
               f'attachment; filename="{render.file_name(key, utcnow(), fmt)}"'}
    if fmt == "csv":
        return StreamingResponse(content, media_type=media_type, headers=headers)
    return Response(content, media_type=media_type, headers=headers)
