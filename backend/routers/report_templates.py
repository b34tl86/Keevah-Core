"""Saved report templates (#49): save, change, share, clone and delete. Listing, opening and running are Task 5's.

The organisation comes from ?tenant_id= through org_scope, never from the body. Who may change a template is
templates.can_manage: its owner (who also needs reports.build), or a Share holder who sees every department.
"""
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import update
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import get_db, org_scope
from backend.models import ReportTemplate, Role
from backend.permissions import Cap
from backend.routers.reports import REPORT_NOT_FOUND, report_context
from backend.schemas.report_templates import (
    SharesIn,
    SharesOut,
    TemplateChange,
    TemplateClone,
    TemplateCreate,
    TemplateOut,
)
from backend.schemas.reports import ReportFilters
from backend.services import audit_service
from backend.services.reports import templates
from backend.services.reports.audit import audit_filters
from backend.services.reports.filters import NO_DEPARTMENT, NOBODY, department_label
from backend.services.reports.registry import REPORTS, ReportContext
from backend.services.scope import OrgScope

router = APIRouter(prefix="/api/reports/templates", tags=["reports"])

VIEW = org_scope(Cap.REPORTS_VIEW, allow_platform=True)
BUILD = org_scope(Cap.REPORTS_VIEW, Cap.REPORTS_BUILD, allow_platform=True)
SHARE = org_scope(Cap.REPORTS_VIEW, Cap.REPORTS_SHARE, allow_platform=True)
NO_NAME = "A colleague"


def _shared_with(db: Session, template: ReportTemplate) -> list[str]:
    names = []
    for share in template.shares:
        if share.role_id is not None:
            role = db.get(Role, share.role_id)
            names.append(role.name if role is not None else "")
        else:
            names.append(department_label(share.department))
    return sorted((n for n in names if n), key=lambda n: (n.casefold(), n))


def _out(db: Session, scope: OrgScope, template: ReportTemplate, ctx: ReportContext) -> TemplateOut:
    try:
        filters = templates.filters_for(scope, template, ctx.people_departments)
        if filters.people == [NOBODY]:
            filters = filters.model_copy(update={"people": []})  # shown as none chosen; the run stays empty
    except templates.Unreadable:
        filters = None
    try:
        templates.template_request(db, scope, template, 1, None, True)
        problem = None
    except templates.TemplateRefused as refused:
        problem = refused.detail
    manage = templates.can_manage(scope, template)
    report = REPORTS.get(template.report_key)
    return TemplateOut(
        id=template.id, name=template.name, report_key=template.report_key,
        report_title=report.title if report else template.report_key,
        owner_name=template.owner.full_name or NO_NAME, is_owner=templates.is_owner(scope, template),
        can_manage=manage, shared_with=_shared_with(db, template), tenant_id=template.tenant_id,
        updated_at=template.updated_at, version=template.version, filters=filters, sort=template.sort,
        desc=template.desc, problem=problem,
        shares=SharesOut(roles=sorted(s.role_id for s in template.shares if s.role_id is not None),
                         departments=sorted(s.department for s in template.shares if s.department is not None))
        if manage else None)


def _audit_filters(filters: ReportFilters, scope: OrgScope, ctx: ReportContext) -> dict:
    filters = filters.model_copy(update={"tenant_id": scope.tenant_id})  # never the organisation the body names
    return audit_filters(filters, known_people=frozenset(ctx.people_departments),
                         known_departments=frozenset(ctx.department_labels) | {NO_DEPARTMENT})


def _no_caller_number_in_all(scope: OrgScope, filters: ReportFilters) -> None:
    """No organisation's erase could reach a number saved in the all-organisations view (Ruling 11)."""
    if scope.tenant is None and filters.caller_number:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, templates.CALLER_ALL_ORGS)


def _manageable(db: Session, scope: OrgScope, template_id: int) -> ReportTemplate:
    template = templates.visible_template(db, scope, template_id)
    if not templates.can_manage(scope, template):
        raise HTTPException(status.HTTP_403_FORBIDDEN, templates.NOT_YOURS)
    return template


def _changing(scope: OrgScope, template: ReportTemplate) -> None:
    """The owner changes only with reports.build; a Share holder changing someone else's needs reports.share, which
    can_manage already checked (Ruling 6)."""
    if templates.is_owner(scope, template):
        scope.require(Cap.REPORTS_BUILD)


def _claim(db: Session, template: ReportTemplate, version: int) -> None:
    """Bump the version only if it is still `version`, in one statement, so two changes from the same version can't
    both win; the loser gets the stale answer and nothing it did is kept."""
    claimed = db.execute(update(ReportTemplate).where(ReportTemplate.id == template.id,
                                                      ReportTemplate.version == version)
                         .values(version=version + 1, updated_at=utcnow()), execution_options={
                             "synchronize_session": False})
    if claimed.rowcount == 0:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, templates.STALE)


@router.post("", response_model=TemplateOut, status_code=status.HTTP_201_CREATED)
def save_template(body: TemplateCreate, request: Request, db: Session = Depends(get_db),
                  scope: OrgScope = Depends(BUILD)) -> TemplateOut:
    if body.report_key not in REPORTS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, REPORT_NOT_FOUND)
    sharing = bool(body.shares.roles or body.shares.departments)
    if sharing:
        scope.require(Cap.REPORTS_SHARE)
    _no_caller_number_in_all(scope, body.filters)
    templates.check_room(db, scope)
    templates.check_departments(db, scope, body.filters.departments)
    saved = templates.saved_filters(body.filters)
    template = ReportTemplate(
        tenant_id=scope.tenant_id, owner_user_id=scope.user.id, owner_membership_id=scope.membership_id,
        name=body.name, report_key=body.report_key, filters=saved, sort=body.sort, desc=body.desc)
    db.add(template)
    if sharing:
        templates.set_shares(db, scope, template, body.shares.roles, body.shares.departments)
    db.flush()
    ctx = report_context(db, scope, for_export=False)
    audit_service.record_in(db, scope, "reports.template_saved", request=request, target_type="report_template",
                            target_id=template.id, details={
                                "report": body.report_key, "filters": _audit_filters(body.filters, scope, ctx),
                                "shares": {"roles": len(body.shares.roles),
                                           "departments": len(body.shares.departments)}})
    db.commit()
    db.refresh(template)
    return _out(db, scope, template, ctx)


@router.patch("/{template_id}", response_model=TemplateOut)
def change_template(template_id: int, body: TemplateChange, request: Request, db: Session = Depends(get_db),
                    scope: OrgScope = Depends(VIEW)) -> TemplateOut:
    template = _manageable(db, scope, template_id)
    _changing(scope, template)
    if body.version != template.version:
        raise HTTPException(status.HTTP_409_CONFLICT, templates.STALE)
    sent = body.model_fields_set
    changed = []
    ctx = report_context(db, scope, for_export=False)
    _claim(db, template, body.version)
    shown: ReportFilters | None = None
    if "filters" in sent and body.filters is not None:
        _no_caller_number_in_all(scope, body.filters)
        # Anyone but the owner keeps the saved number and match, read from the stored dict so it works even when the
        # rest no longer validates.
        stored = template.filters or {}
        saved = ReportFilters.model_construct(caller_number=stored.get("caller_number"),
                                              caller_match=stored.get("caller_match") or "exact")
        shown = templates.apply_edit(scope, template, saved, body.filters)
        templates.check_departments(db, scope, shown.departments)
        template.filters = templates.saved_filters(shown)
        changed.append("filters")
    if "name" in sent and body.name is not None:
        template.name = body.name
        changed.append("name")
    if "desc" in sent and body.desc is not None:
        template.desc = body.desc
        changed.append("desc")
    if "sort" in sent:
        template.sort = body.sort
        changed.append("sort")
    if shown is None:
        try:
            shown = templates.load_filters(template)
        except templates.Unreadable:
            shown = None
    details: dict = {"report": template.report_key, "changed": changed}
    if shown is not None:
        details["filters"] = _audit_filters(shown, scope, ctx)
    audit_service.record_in(db, scope, "reports.template_changed", request=request, target_type="report_template",
                            target_id=template.id, details=details)
    db.commit()
    db.refresh(template)
    return _out(db, scope, template, ctx)


@router.put("/{template_id}/shares", response_model=TemplateOut)
def share_template(template_id: int, body: SharesIn, request: Request, db: Session = Depends(get_db),
                   scope: OrgScope = Depends(SHARE)) -> TemplateOut:
    template = _manageable(db, scope, template_id)
    _changing(scope, template)
    seen = template.version
    templates.set_shares(db, scope, template, body.roles, body.departments)
    _claim(db, template, seen)
    audit_service.record_in(db, scope, "reports.template_shared", request=request, target_type="report_template",
                            target_id=template.id, details={
                                "roles": sorted(set(body.roles)), "departments": sorted(set(body.departments))})
    db.commit()
    db.refresh(template)
    return _out(db, scope, template, report_context(db, scope, for_export=False))


@router.post("/{template_id}/clone", response_model=TemplateOut, status_code=status.HTTP_201_CREATED)
def clone_template(template_id: int, body: TemplateClone, request: Request, db: Session = Depends(get_db),
                   scope: OrgScope = Depends(BUILD)) -> TemplateOut:
    source = templates.visible_template(db, scope, template_id)
    templates.check_room(db, scope)
    ctx = report_context(db, scope, for_export=False)
    try:
        filters = templates.filters_for(scope, source, ctx.people_departments)
    except templates.Unreadable:
        raise HTTPException(status.HTTP_409_CONFLICT, templates.UNREADABLE) from None
    if filters.people == [NOBODY]:
        raise HTTPException(status.HTTP_409_CONFLICT, templates.NO_PEOPLE_LEFT)
    filters = filters.model_copy(update={"caller_number": None, "caller_match": "exact"})
    copy = ReportTemplate(
        tenant_id=scope.tenant_id, owner_user_id=scope.user.id, owner_membership_id=scope.membership_id,
        name=body.name, report_key=source.report_key, filters=templates.saved_filters(filters), sort=source.sort,
        desc=source.desc)
    db.add(copy)
    db.flush()
    audit_service.record_in(db, scope, "reports.template_cloned", request=request, target_type="report_template",
                            target_id=copy.id, details={"report": copy.report_key, "from_template": source.id})
    db.commit()
    db.refresh(copy)
    return _out(db, scope, copy, ctx)


@router.delete("/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_template(template_id: int, request: Request, db: Session = Depends(get_db),
                    scope: OrgScope = Depends(VIEW)) -> Response:
    template = _manageable(db, scope, template_id)
    audit_service.record_in(db, scope, "reports.template_deleted", request=request, target_type="report_template",
                            target_id=template.id, details={"report": template.report_key,
                                                            "shares": len(template.shares)})
    db.delete(template)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
