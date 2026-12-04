"""Saved report templates (#49): list, open, run, download, save, change, share, clone and delete.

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
from backend.middleware.rate_limit import limit_per_user
from backend.routers.reports import _EXPORT, _RUN, REPORT_NOT_FOUND, EXPORT, _checked, export_response
from backend.schemas.report_templates import (
    ShareOption,
    ShareOptions,
    SharesIn,
    SharesOut,
    TemplateChange,
    TemplateClone,
    TemplateCreate,
    TemplateExport,
    TemplateList,
    TemplateOut,
    TemplateRun,
    TemplateSummary,
)
from backend.schemas.report_builder import CustomDefinition, check_request
from backend.schemas.reports import DepartmentOption, ReportFilters, ReportResult
from backend.services import audit_service, roles
from backend.services.reports import custom, registry, schedules, templates
from backend.services.reports.audit import audit_definition, audit_filters
from backend.services.reports.filters import NO_DEPARTMENT, NOBODY, department_keys, department_label
from backend.services.reports.refusals import ONLY_CUSTOM
from backend.services.reports.registry import CUSTOM, ReportContext, report_def
from backend.services.reports.render import report_context
from backend.services.scope import OrgScope

router = APIRouter(prefix="/api/reports/templates", tags=["reports"])

VIEW = org_scope(Cap.REPORTS_VIEW, allow_platform=True)
BUILD = org_scope(Cap.REPORTS_VIEW, Cap.REPORTS_BUILD, allow_platform=True)
SHARE = org_scope(Cap.REPORTS_VIEW, Cap.REPORTS_SHARE, allow_platform=True)
NO_NAME = templates.NO_NAME


def _reach(scope: OrgScope, template: ReportTemplate) -> tuple[list[int], list[str], bool]:
    """The role ids and department keys this viewer may choose among (a limited viewer: their own departments, no
    roles: _share_options), and whether the template is shared with anything else, which they can't see or change."""
    role_ids = sorted(s.role_id for s in template.shares if s.role_id is not None)
    departments = sorted(s.department for s in template.shares if s.department is not None)
    if scope.departments is None:
        return role_ids, departments, False
    mine = [d for d in departments if d in scope.departments]
    return [], mine, len(mine) < len(role_ids) + len(departments)


def _shared_with(db: Session, scope: OrgScope, template: ReportTemplate) -> list[str]:
    role_ids, departments, _ = _reach(scope, template)
    names = []
    for role_id in role_ids:
        role = db.get(Role, role_id)
        names.append(role.name if role is not None else "")
    names += [department_label(d) for d in departments]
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
        refusal = templates.custom_refusal(scope, template)  # the owner sees why they can't run it
        problem = (refusal.detail if refusal is not None
                   else None if templates.may_run(scope, template) else templates.NEEDS_CALL_LOGS)
    except templates.TemplateRefused as refused:
        problem = refused.detail
    summary = _summary(db, scope, template)
    reach = _reach(scope, template)
    return TemplateOut(
        **summary.model_dump(), version=template.version, filters=filters, sort=template.sort,
        desc=template.desc, problem=problem,
        shares=SharesOut(roles=reach[0], departments=reach[1]) if summary.can_manage else None,
        has_other_shares=summary.can_manage and reach[2], definition=template.definition)


def _summary(db: Session, scope: OrgScope, template: ReportTemplate) -> TemplateSummary:
    report = report_def(template.report_key)
    return TemplateSummary(
        id=template.id, name=template.name, report_key=template.report_key,
        report_title=report.title if report else template.report_key,
        owner_name=template.owner.full_name or NO_NAME, is_owner=templates.is_owner(scope, template),
        can_manage=templates.can_manage(scope, template),
        # Other departments' and roles' names are for the people who manage the template, not its recipients
        shared_with=_shared_with(db, scope, template) if templates.can_manage(scope, template) else [],
        tenant_id=template.tenant_id, updated_at=template.updated_at)


def _audit_filters(filters: ReportFilters, scope: OrgScope, ctx: ReportContext) -> dict:
    filters = filters.model_copy(update={"tenant_id": scope.tenant_id})  # never the organisation the body names
    return audit_filters(filters, known_people=frozenset(ctx.people_departments),
                         known_departments=frozenset(ctx.department_labels) | {NO_DEPARTMENT})


def _definition_details(definition: CustomDefinition | None) -> dict:
    """What a template's audit line keeps of its definition: audit_definition, never a label; nothing without one."""
    return {} if definition is None else {"definition": audit_definition(definition)}


def _definition_of(template: ReportTemplate) -> CustomDefinition | None:
    return templates.saved_definition(template) if template.report_key == CUSTOM.key else None


def _custom_fits(scope: OrgScope, template: ReportTemplate, filters: ReportFilters,
                 sent: CustomDefinition | None) -> None:
    """A changed custom template as it will be (its filters and sort, overlaid by the change) must still run for the
    person changing it: 422 with the reason. A saved definition that no longer reads, left unchanged, stays as it is
    (StaleDefinition) until someone sends a new one."""
    try:
        definition = sent or templates.saved_definition(template)
    except templates.StaleDefinition:
        return
    try:
        check_request(filters, definition, template.sort)
    except ValueError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    _checked(CUSTOM, filters, scope, definition=definition)


def _no_caller_number_in_all(scope: OrgScope, filters: ReportFilters) -> None:
    """No organisation's erase could reach a number saved in the all-organisations view (Ruling 11)."""
    if scope.tenant is None and filters.caller_number:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, templates.CALLER_ALL_ORGS)


def _runnable(db: Session, scope: OrgScope, template_id: int) -> ReportTemplate:
    """The template, if this person sees it and may run its report; otherwise 404, as for the report itself. Only its
    owner still sees one they can't run (templates.is_visible), and running, downloading or copying it is refused."""
    template = templates.visible_template(db, scope, template_id)
    if not templates.may_run(scope, template):
        raise HTTPException(status.HTTP_404_NOT_FOUND, REPORT_NOT_FOUND)
    return template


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


def _share_options(db: Session, scope: OrgScope) -> ShareOptions | None:
    if scope.tenant is None or not scope.can(Cap.REPORTS_SHARE):
        return None
    keys = department_keys([scope.tenant]) - {NO_DEPARTMENT}
    if scope.departments is not None:
        keys &= scope.departments
    options = sorted((DepartmentOption(key=k, label=department_label(k)) for k in keys),
                     key=lambda o: (o.label.casefold(), o.key))
    visible_roles = [] if scope.departments is not None else roles.visible(db, scope.tenant.id)
    return ShareOptions(roles=[ShareOption(id=r.id, name=r.name) for r in visible_roles], departments=options)


def _refused(refusal: templates.TemplateRefused) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, refusal.detail)


@router.get("", response_model=TemplateList)
def list_templates(db: Session = Depends(get_db), scope: OrgScope = Depends(VIEW)) -> TemplateList:
    summaries = [_summary(db, scope, t) for t in templates.visible_templates(db, scope)]
    return TemplateList(
        mine=[s for s in summaries if s.is_owner], shared=[s for s in summaries if not s.is_owner],
        share_options=_share_options(db, scope), can_build=scope.can(Cap.REPORTS_BUILD))


@router.get("/{template_id}", response_model=TemplateOut)
def open_template(template_id: int, db: Session = Depends(get_db), scope: OrgScope = Depends(VIEW)) -> TemplateOut:
    template = templates.visible_template(db, scope, template_id)
    return _out(db, scope, template, report_context(db, scope, for_export=False))


@router.post("/{template_id}/run", response_model=ReportResult)
def run_template(template_id: int, body: TemplateRun, request: Request, db: Session = Depends(get_db),
                 scope: OrgScope = Depends(VIEW)) -> ReportResult:
    """The template as the viewer's own access sees it. Unsaved filters are for those who may change the template:
    anyone else is refused (not ignored), whatever else they hold. Then the same rules as run_report."""
    template = _runnable(db, scope, template_id)
    if body.filters is not None:
        if not templates.can_manage(scope, template):
            raise HTTPException(status.HTTP_403_FORBIDDEN, templates.NOT_YOURS)
        _changing(scope, template)
    dates = None
    if body.dates is not None:  # the period alone is open to anyone who can open the template
        dates = {"range": body.dates.range, "date_from": body.dates.date_from if body.dates.range == "custom" else None,
                 "date_to": body.dates.date_to if body.dates.range == "custom" else None}
    limit_per_user(_RUN, "report-run", scope.user.id)
    try:
        asked = templates.template_request(db, scope, template, body.page, body.sort, body.desc,
                                           edited=body.filters, page_size=body.page_size, dates=dates)
    except templates.TemplateRefused as refusal:
        raise _refused(refusal) from None
    report = report_def(template.report_key)
    asked = asked.model_copy(update={"filters": _checked(report, asked.filters, scope, definition=asked.definition)})
    ctx = report_context(db, scope, for_export=False)
    if registry.waits(db, report, asked.filters, asked.definition):
        return registry.preparing(report, asked.filters, scope, ctx)
    # The builder narrows the filters to the viewer's departments and people (scoped_filters), as run_report relies on
    result = report.build(db, scope, asked, ctx)
    registry.audit_view(db, scope, report, asked.filters, result, request, ctx, asked.definition)
    return result


@router.post("/{template_id}/export")
def export_template(template_id: int, body: TemplateExport, request: Request, db: Session = Depends(get_db),
                    scope: OrgScope = Depends(EXPORT)) -> Response:
    template = _runnable(db, scope, template_id)
    limit_per_user(_EXPORT, "report-export", scope.user.id)
    try:
        report_request = templates.template_request(db, scope, template, 1, body.sort, body.desc)
    except templates.TemplateRefused as refusal:
        raise _refused(refusal) from None
    report = report_def(template.report_key)
    filters = _checked(report, report_request.filters, scope, definition=report_request.definition)
    if registry.waits(db, report, filters, report_request.definition):
        raise HTTPException(status.HTTP_409_CONFLICT, registry.PREPARING)
    report_request = report_request.model_copy(update={"filters": filters})
    return export_response(db, scope, request, template.report_key, report_request, body.format,
                           template_id=template.id)


@router.post("", response_model=TemplateOut, status_code=status.HTTP_201_CREATED)
def save_template(body: TemplateCreate, request: Request, db: Session = Depends(get_db),
                  scope: OrgScope = Depends(BUILD)) -> TemplateOut:
    report = report_def(body.report_key)
    if report is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, REPORT_NOT_FOUND)
    # What isn't saved goes first, so a list that would be dropped anyway never refuses the save
    filters = templates.without_unsaved(body.filters)
    # A template of a report the saver may run, as it would run
    _checked(report, filters, scope, definition=body.definition)
    sharing = bool(body.shares.roles or body.shares.departments)
    if sharing:
        scope.require(Cap.REPORTS_SHARE)
    _no_caller_number_in_all(scope, filters)
    templates.check_room(db, scope)
    templates.check_departments(db, scope, filters.departments)
    saved = templates.saved_filters(filters)
    template = ReportTemplate(
        tenant_id=scope.tenant_id, owner_user_id=scope.user.id, owner_membership_id=scope.membership_id,
        name=body.name, report_key=body.report_key, filters=saved, sort=body.sort, desc=body.desc,
        definition=body.definition.model_dump(mode="json") if body.definition is not None else None)
    db.add(template)
    if sharing:
        templates.set_shares(db, scope, template, body.shares.roles, body.shares.departments)
    db.flush()
    ctx = report_context(db, scope, for_export=False)
    audit_service.record_in(db, scope, "reports.template_saved", request=request, target_type="report_template",
                            target_id=template.id, details={
                                "report": body.report_key, "filters": _audit_filters(filters, scope, ctx),
                                "shares": {"roles": len(set(body.shares.roles)),
                                           "departments": len(set(body.shares.departments))},
                                **_definition_details(body.definition)})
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
    report = report_def(template.report_key)
    if "definition" in sent and (report is CUSTOM) != (body.definition is not None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            ONLY_CUSTOM if body.definition is not None else custom.CHOOSE_COLUMNS)
    changed = []
    ctx = report_context(db, scope, for_export=False)
    _claim(db, template, body.version)
    schedules.template_edited(db, template, scope.user)
    shown: ReportFilters | None = None
    if "filters" in sent and body.filters is not None:
        _no_caller_number_in_all(scope, body.filters)
        shown = templates.without_unsaved(templates.apply_edit(scope, template, body.filters, ctx.people_departments))
        if report is not None and report is not CUSTOM:  # as it would run; an unknown report stays Unreadable
            _checked(report, shown, scope)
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
    if body.definition is not None:
        template.definition = body.definition.model_dump(mode="json")
        changed.append("definition")
    if shown is None:
        try:
            shown = templates.load_filters(template)
        except templates.Unreadable:
            shown = None
    if report is CUSTOM and sent & {"filters", "sort", "definition"} and shown is not None:
        _custom_fits(scope, template, shown, body.definition)
    details: dict = {"report": template.report_key, "changed": changed}
    if shown is not None:
        details["filters"] = _audit_filters(shown, scope, ctx)
    if body.definition is not None:
        details.update(_definition_details(body.definition))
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
    schedules.template_edited(db, template, scope.user)
    audit_service.record_in(db, scope, "reports.template_shared", request=request, target_type="report_template",
                            target_id=template.id, details={
                                "roles": sorted(s.role_id for s in template.shares if s.role_id is not None),
                                "departments": sorted(s.department for s in template.shares if s.department is not None)})
    db.commit()
    db.refresh(template)
    return _out(db, scope, template, report_context(db, scope, for_export=False))


@router.post("/{template_id}/clone", response_model=TemplateOut, status_code=status.HTTP_201_CREATED)
def clone_template(template_id: int, body: TemplateClone, request: Request, db: Session = Depends(get_db),
                   scope: OrgScope = Depends(BUILD)) -> TemplateOut:
    source = _runnable(db, scope, template_id)  # never a copy of a report they can't run
    refusal = templates.custom_refusal(scope, source)  # its owner still sees one they can't run: not copied
    if refusal is not None:
        raise HTTPException(refusal.status, refusal.detail)
    if report_def(source.report_key).needs_number:  # its number isn't copied, so the copy could never run
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, templates.CALLER_HISTORY_NOT_COPIED)
    templates.check_room(db, scope)
    ctx = report_context(db, scope, for_export=False)
    try:
        templates.template_request(db, scope, source, 1, None, True)  # one that refuses to run isn't copied wider
        filters = templates.filters_for(scope, source, ctx.people_departments)
    except templates.TemplateRefused as refusal:
        raise _refused(refusal) from None
    if filters.people == [NOBODY]:
        raise HTTPException(status.HTTP_409_CONFLICT, templates.NO_PEOPLE_LEFT)
    filters = filters.model_copy(update={"caller_number": None, "caller_match": "exact"})
    copy = ReportTemplate(
        tenant_id=scope.tenant_id, owner_user_id=scope.user.id, owner_membership_id=scope.membership_id,
        name=body.name, report_key=source.report_key, filters=templates.saved_filters(filters), sort=source.sort,
        desc=source.desc, definition=source.definition)  # as it is: template_request above read it
    db.add(copy)
    db.flush()
    audit_service.record_in(db, scope, "reports.template_cloned", request=request, target_type="report_template",
                            target_id=copy.id, details={"report": copy.report_key, "from_template": source.id,
                                                        **_definition_details(_definition_of(source))})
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
    templates.delete_template(db, template)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
