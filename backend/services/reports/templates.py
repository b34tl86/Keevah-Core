"""Who sees a saved report template, who may change it, and what it runs as.

A template is private to its owner until shared with roles or departments. Everything is checked against the
viewer's organisation first, so a template id from another organisation is simply "not found".
"""
from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import ReportTemplate
from backend.permissions import Cap
from backend.schemas.reports import ReportFilters, ReportRequest
from backend.services.reports.filters import (
    NO_DEPARTMENT,
    department_keys,
    tenants_in_view,
)
from backend.services.reports.registry import REPORTS
from backend.services.scope import OrgScope

TEMPLATE_NOT_FOUND = "Template not found"
MISSING_DEPARTMENT = "This template names a department that no longer exists"
OUTSIDE_DEPARTMENTS = "This template covers only departments you can't see"
UNREADABLE = "This template's filters can't be used any more. Delete it, or save a new one from a ready-made report."
MAX_TEMPLATES = 500  # the most an organisation can have


class TemplateRefused(Exception):
    detail = ""

    def __init__(self, detail: str | None = None):
        if detail is not None:
            self.detail = detail
        super().__init__(self.detail)


class MissingDepartment(TemplateRefused):
    detail = MISSING_DEPARTMENT  # never names the department: a limited recipient must not learn its key


class OutsideDepartments(TemplateRefused):
    detail = OUTSIDE_DEPARTMENTS


class Unreadable(TemplateRefused):
    detail = UNREADABLE


def is_owner(scope: OrgScope, template: ReportTemplate) -> bool:
    return template.owner_user_id == scope.user.id and template.owner_membership_id == scope.membership_id


def is_visible(scope: OrgScope, template: ReportTemplate) -> bool:
    if template.tenant_id != scope.tenant_id:
        return False
    if is_owner(scope, template):
        return True
    if template.tenant_id is None or not template.shares:
        return False
    if scope.departments is None and scope.can(Cap.REPORTS_SHARE):
        return True
    for share in template.shares:
        if share.role_id is not None:
            if scope.role is not None and share.role_id == scope.role.id:
                return True
        elif scope.departments is None or share.department in scope.departments:
            return True
    return False


def visible_template(db: Session, scope: OrgScope, template_id: int) -> ReportTemplate:
    template = db.get(ReportTemplate, template_id)
    if template is None or not is_visible(scope, template):
        raise HTTPException(status.HTTP_404_NOT_FOUND, TEMPLATE_NOT_FOUND)
    return template


def visible_templates(db: Session, scope: OrgScope) -> list[ReportTemplate]:
    rows = db.scalars(select(ReportTemplate).where(ReportTemplate.tenant_id == scope.tenant_id).limit(MAX_TEMPLATES))
    return sorted((t for t in rows if is_visible(scope, t)), key=lambda t: (t.name.casefold(), t.id))


def can_manage(scope: OrgScope, template: ReportTemplate) -> bool:
    return is_owner(scope, template) or (
        bool(template.shares) and scope.departments is None and scope.can(Cap.REPORTS_SHARE))


def load_filters(template: ReportTemplate) -> ReportFilters:
    """The saved filters, or Unreadable when they no longer validate or the report is gone (R9)."""
    if template.report_key not in REPORTS:
        raise Unreadable
    try:
        return ReportFilters.model_validate({k: v for k, v in (template.filters or {}).items() if k != "tenant_id"})
    except ValidationError:
        raise Unreadable from None


def apply_edit(scope: OrgScope, template: ReportTemplate, saved: ReportFilters, edited: ReportFilters) -> ReportFilters:
    """A manager's unsaved change. Only the owner may change the caller number: anyone else keeps the saved number
    and match, whatever the edit holds (Ruling 8)."""
    if is_owner(scope, template):
        return edited
    return edited.model_copy(update={"caller_number": saved.caller_number, "caller_match": saved.caller_match})


def template_request(db: Session, scope: OrgScope, template: ReportTemplate, page: int, sort: str | None, desc: bool,
                     *, edited: ReportFilters | None = None, page_size: int = 50) -> ReportRequest:
    filters = load_filters(template)
    if edited is not None:
        filters = apply_edit(scope, template, filters, edited)
    known = department_keys(tenants_in_view(db, scope))
    for name in filters.departments:
        if name != NO_DEPARTMENT and name not in known:
            raise MissingDepartment
    if scope.departments is not None and filters.departments and not set(filters.departments) & scope.departments:
        raise OutsideDepartments
    update: dict = {"tenant_id": scope.tenant_id}
    if filters.caller_number and not is_owner(scope, template):
        update["mask_numbers"] = True
    return ReportRequest(filters=filters.model_copy(update=update), page=page, page_size=page_size, sort=sort,
                         desc=desc)
