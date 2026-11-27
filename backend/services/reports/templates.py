"""Who sees a saved report template, who may change it, and what it runs as.

A template is private to its owner until shared with roles or departments. Everything is checked against the
viewer's organisation first, so a template id from another organisation is simply "not found".
"""
import json
from collections.abc import Callable

from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from backend.models import Membership, ReportTemplate, ReportTemplateShare, User
from backend.permissions import Cap
from backend.schemas.report_builder import CustomDefinition
from backend.schemas.reports import ReportFilters, ReportRequest
from backend.services import audit_service, roles
from backend.services.memberships import UNKNOWN_DEPARTMENT
from backend.services.reports.filters import (
    NO_DEPARTMENT,
    department_keys,
    mask_number,
    scoped_filters,
    tenants_in_view,
)
from backend.services.reports import custom
from backend.services.reports.refusals import CustomRefused
from backend.services.reports.registry import CUSTOM, report_def, runnable
from backend.services.scope import OrgScope

TEMPLATE_NOT_FOUND = "Template not found"
MISSING_DEPARTMENT = "This template names a department that no longer exists"
OUTSIDE_DEPARTMENTS = "This template covers only departments you can't see"
UNREADABLE = "This template's filters can't be used any more. Delete it, or save a new one from a ready-made report."
NEEDS_CALL_LOGS = "You need View call logs to run this report."  # the owner's own template of a report they can't run
STALE_DEFINITION = "This report uses a column that's no longer offered. Edit it to choose another."
NO_NAME = "A colleague"  # shown for a person who has no full name, never their address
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


class StaleDefinition(Unreadable):
    """A custom template whose saved definition no longer reads (a column that's gone, say). Never dropped to what
    still reads: it is refused until someone edits it."""

    detail = STALE_DEFINITION


def is_owner(scope: OrgScope, template: ReportTemplate) -> bool:
    return template.owner_user_id == scope.user.id and template.owner_membership_id == scope.membership_id


def is_visible(scope: OrgScope, template: ReportTemplate) -> bool:
    if template.tenant_id != scope.tenant_id:
        return False
    if is_owner(scope, template):
        return True  # even one they can't run: they see it, with NEEDS_CALL_LOGS, and may delete it
    if not may_run(scope, template):
        return False  # hidden, as the report itself is (F8)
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


def may_run(scope: OrgScope, template: ReportTemplate) -> bool:
    """Whether this person may run the template's report. A report that is gone counts as runnable, so the template
    still shows as Unreadable. A custom template that refuses someone other than its owner (custom.refusal: grouped
    by caller without View call logs, or no column open to them) is hidden from them, as the report would be; its
    owner still sees it, with the refusal as its problem."""
    report = report_def(template.report_key)
    if report is None:
        return True
    if not runnable(report, scope):
        return False
    return report is not CUSTOM or is_owner(scope, template) or custom_refusal(scope, template) is None


def saved_definition(template: ReportTemplate) -> CustomDefinition:
    """A custom template's definition, or StaleDefinition when it no longer reads."""
    try:
        return CustomDefinition.model_validate(template.definition)
    except ValidationError:
        raise StaleDefinition from None


def custom_refusal(scope: OrgScope, template: ReportTemplate) -> CustomRefused | None:
    """Why this person can't run a custom template (custom.refusal); None for any other template, or one whose
    definition no longer reads (that is StaleDefinition, shown as such)."""
    if template.report_key != CUSTOM.key:
        return None
    try:
        definition = saved_definition(template)
    except StaleDefinition:
        return None
    return custom.refusal(scope, definition)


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
    if report_def(template.report_key) is None:
        raise Unreadable
    if not isinstance(template.filters, dict):
        raise Unreadable
    try:
        return ReportFilters.model_validate({k: v for k, v in template.filters.items() if k != "tenant_id"})
    except ValidationError:
        raise Unreadable from None


def apply_edit(scope: OrgScope, template: ReportTemplate, edited: ReportFilters,
               people_departments: dict[str, str | None]) -> ReportFilters:
    """The one rule for a manager's edit, for a Run preview and for Save alike. Only the owner may change the caller
    number: anyone else keeps the saved number and match, whatever the edit holds (Ruling 8). A department-limited
    editor speaks only for the people and departments they can see; the rest stay as saved (keep_out_of_access). Reads
    the stored dict, so it works even when the rest no longer validates."""
    stored = template.filters if isinstance(template.filters, dict) else {}
    if not is_owner(scope, template):
        edited = edited.model_copy(update={"caller_number": stored.get("caller_number"),
                                           "caller_match": stored.get("caller_match") or "exact"})
    return keep_out_of_access(scope, stored, edited, people_departments)


def keep_out_of_access(scope: OrgScope, stored: dict, edited: ReportFilters,
                       people_departments: dict[str, str | None]) -> ReportFilters:
    """A department-limited editor never sees saved people and departments outside their access (filters_for), so
    their edit can only speak for the part they see: that part comes from `edited` (anything new outside their access
    is dropped), the rest stays as `stored`. It can never widen ([] never replaces a saved list that held entries they
    can't see) or drop what they can't see. Departments left empty by them while others are kept become their own
    departments, so the template never holds only departments they can't see."""
    if scope.departments is None:
        return edited
    mine = scope.departments
    keep_departments = [d for d in stored.get("departments") or [] if isinstance(d, str) and d not in mine]
    keep_people = [p for p in stored.get("people") or [] if isinstance(p, str) and people_departments.get(p) not in mine]
    departments = [d for d in edited.departments if d in mine]
    if keep_departments and not departments:
        departments = sorted(mine)
    people = [p for p in edited.people if people_departments.get(p) in mine]
    return edited.model_copy(update={"departments": list(dict.fromkeys(departments + keep_departments)),
                                     "people": list(dict.fromkeys(people + keep_people))})


def template_request(db: Session, scope: OrgScope, template: ReportTemplate, page: int, sort: str | None, desc: bool,
                     *, edited: ReportFilters | None = None, page_size: int = 50,
                     dates: dict | None = None) -> ReportRequest:
    filters = load_filters(template)
    if dates is not None:  # the period only; the rest stays as saved, then narrows to the viewer below
        filters = filters.model_copy(update=dates)
    if edited is not None:
        from backend.services.reports.render import people_departments  # here: render builds on this module

        known_people = people_departments(tenants_in_view(db, scope), scope) if scope.departments is not None else {}
        filters = apply_edit(scope, template, edited, known_people)
    known = department_keys(tenants_in_view(db, scope))
    for name in filters.departments:
        if name != NO_DEPARTMENT and name not in known:
            raise MissingDepartment
    if scope.departments is not None and filters.departments and not set(filters.departments) & scope.departments:
        raise OutsideDepartments
    update: dict = {"tenant_id": scope.tenant_id}
    if filters.caller_number and not is_owner(scope, template):
        update["mask_numbers"] = True
    filters = filters.model_copy(update=update)
    if template.report_key != CUSTOM.key:
        return ReportRequest(filters=filters, page=page, page_size=page_size, sort=sort, desc=desc)
    definition = saved_definition(template)
    try:
        return ReportRequest(filters=filters, page=page, page_size=page_size, sort=sort, desc=desc,
                             definition=definition)
    except ValidationError as error:  # a period or a sort the definition doesn't fit: say which, never a 500
        raise TemplateRefused(first_message(error)) from None


def first_message(error: ValidationError) -> str:
    """A validator's own words (check_request's), without pydantic's "Value error, " in front."""
    found = error.errors()[0]
    cause = found.get("ctx", {}).get("error")
    return str(cause) if cause is not None else found["msg"]


# --- saving (Task 4)
PERSON_LIMIT = 100
ORGANISATION_LIMIT = 500
SHARE_LIMIT = 20
FILTERS_LIMIT = 16 * 1024

NOT_YOURS = "Clone this template to make a copy you can change."
STALE = "Someone changed this template meanwhile. Reload it to see their changes."
PERSON_FULL = "You have {limit} templates here. Delete one to save another."
ORGANISATION_FULL = "This organisation has {limit} templates. Delete one to save another."
TOO_MANY_SHARES = "Share with at most {limit} roles and departments."
FILTERS_TOO_LONG = "These filters are too long to save."
SHARE_ALL_ORGS = "Choose one organisation to share a template."
OWN_DEPARTMENTS_ONLY = "You can share only with your own departments."
CALLER_ALL_ORGS = "Choose one organisation to save a caller-number filter."
NO_PEOPLE_LEFT = "This template names only people you can't see."
CALLER_HISTORY_NOT_COPIED = "A Caller history template can't be copied, because its caller number isn't copied."


def filters_for(scope: OrgScope, template: ReportTemplate, people_departments: dict[str, str | None]) -> ReportFilters:
    """The saved filters as this viewer may see them: narrowed to their own departments and people, with the caller
    number masked for anyone but the owner. Raises Unreadable. A saving owner goes through keep_out_of_access."""
    filters = scoped_filters(load_filters(template), scope, people_departments)
    if is_owner(scope, template):
        return filters
    return filters.model_copy(update={"caller_number": mask_number(filters.caller_number)})


# For one run only, never kept in a template (Ruling 1): so nothing shares, clones or outlives them.
NOT_SAVED = ("number_list", "caller_name", "caller_company", "caller_reference")


def without_unsaved(filters: ReportFilters) -> ReportFilters:
    """The filters as a template keeps them: NOT_SAVED cleared."""
    return filters.model_copy(update={name: ReportFilters.model_fields[name].default for name in NOT_SAVED})


def saved_filters(filters: ReportFilters) -> dict:
    """The one dump every template write stores (create, change and clone), with NOT_SAVED left out."""
    saved = without_unsaved(filters).model_dump(mode="json", exclude_defaults=True, exclude={"tenant_id"})
    if len(json.dumps(saved)) > FILTERS_LIMIT:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, FILTERS_TOO_LONG)
    return saved


def check_departments(db: Session, scope: OrgScope, names: list[str]) -> None:
    known = department_keys(tenants_in_view(db, scope)) | {NO_DEPARTMENT}
    for name in names:
        if name not in known:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, UNKNOWN_DEPARTMENT.format(name=name))


def check_room(db: Session, scope: OrgScope) -> None:
    here = ReportTemplate.tenant_id.is_(None) if scope.tenant_id is None else ReportTemplate.tenant_id == scope.tenant_id
    mine = db.scalar(select(func.count(ReportTemplate.id)).where(here, ReportTemplate.owner_user_id == scope.user.id))
    if mine >= PERSON_LIMIT:
        raise HTTPException(status.HTTP_409_CONFLICT, PERSON_FULL.format(limit=PERSON_LIMIT))
    everyone = db.scalar(select(func.count(ReportTemplate.id)).where(here))
    if everyone >= ORGANISATION_LIMIT:
        raise HTTPException(status.HTTP_409_CONFLICT, ORGANISATION_FULL.format(limit=ORGANISATION_LIMIT))


def set_shares(db: Session, scope: OrgScope, template: ReportTemplate, role_ids: list[int],
               departments: list[str]) -> None:
    """Replace the template's shares with these roles and departments."""
    role_ids = list(dict.fromkeys(role_ids))
    departments = list(dict.fromkeys(departments))
    if scope.tenant is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, SHARE_ALL_ORGS)
    if len(role_ids) + len(departments) > SHARE_LIMIT:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, TOO_MANY_SHARES.format(limit=SHARE_LIMIT))
    kept_roles = {s.role_id for s in template.shares if s.role_id is not None}
    kept_departments = {s.department for s in template.shares if s.department is not None}
    if scope.departments is not None and (set(role_ids) - kept_roles
                                          or not set(departments) - kept_departments <= scope.departments):
        raise HTTPException(status.HTTP_403_FORBIDDEN, OWN_DEPARTMENTS_ONLY)  # only what they ADD is refused
    for role_id in set(role_ids) - kept_roles:
        roles.find(db, scope.tenant.id, role_id)
    known = department_keys([scope.tenant])
    for name in set(departments) - kept_departments:
        if name not in known:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, UNKNOWN_DEPARTMENT.format(name=name))
    if scope.departments is not None:  # what they can't choose stays as it is, whatever they sent
        role_ids = list(dict.fromkeys([*role_ids, *kept_roles]))
        departments = list(dict.fromkeys([*departments, *(d for d in kept_departments if d not in scope.departments)]))
        if len(role_ids) + len(departments) > SHARE_LIMIT:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, TOO_MANY_SHARES.format(limit=SHARE_LIMIT))
    # Change only what differs: a replaced row would be inserted before its twin is deleted, against the unique keys.
    for share in list(template.shares):
        if (share.role_id not in role_ids) if share.role_id is not None else (share.department not in departments):
            template.shares.remove(share)
    have_roles = {s.role_id for s in template.shares}
    have_departments = {s.department for s in template.shares}
    template.shares.extend([ReportTemplateShare(role_id=r) for r in role_ids if r not in have_roles])
    template.shares.extend([ReportTemplateShare(department=d) for d in departments if d not in have_departments])


# --- what a template does not outlive (Task 6): a department, its owner, a caller, the call history
PREFIX_DIGITS = 6  # a shorter starts-with prefix names a country or an area, not a caller


def prune_department_shares(db: Session, tenant_id: int, kept: set[str]) -> int:
    """Delete the department shares of this organisation's templates whose department is not in `kept`. Returns how
    many went. A department created again later starts with no shares."""
    mine = select(ReportTemplate.id).where(ReportTemplate.tenant_id == tenant_id)
    return db.execute(delete(ReportTemplateShare).where(
        ReportTemplateShare.template_id.in_(mine), ReportTemplateShare.department.is_not(None),
        ReportTemplateShare.department.not_in(kept))).rowcount


def remove_owned(db: Session, scope: OrgScope, membership: Membership, request=None) -> int:
    """Delete the templates this membership owns, one audit line each (ids and counts only). Returns the count."""
    owned = list(db.scalars(select(ReportTemplate).where(ReportTemplate.owner_membership_id == membership.id)))
    for template in owned:
        audit_service.record_in(db, scope, "reports.template_deleted", request=request, target_type="report_template",
                                target_id=template.id, details={"report": template.report_key,
                                                                "shares": len(template.shares),
                                                                "why": "owner_removed"})
        delete_template(db, template)
    db.flush()  # before the membership goes: its cascade would otherwise reach the rows first
    return len(owned)


def remove_owned_by_account(db: Session, user: User, actor: User, request=None) -> int:
    """An account is deleted for good: delete every template it owns, in any organisation or across all of them, one
    audit line each in the template's organisation (ids and counts only). Returns the count."""
    owned = list(db.scalars(select(ReportTemplate).where(ReportTemplate.owner_user_id == user.id)))
    for template in owned:
        audit_service.record(db, "reports.template_deleted", tenant_id=template.tenant_id, actor=actor,
                             actor_role="super_admin", request=request, target_type="report_template",
                             target_id=template.id, details={"report": template.report_key,
                                                             "shares": len(template.shares),
                                                             "why": "owner_deleted"})
        delete_template(db, template)
    db.flush()  # before the account goes: its cascade would otherwise reach the rows first
    return len(owned)


def _digits(text: str) -> str:
    return "".join(c for c in text if c.isdigit())


def _written_as(numbers: tuple[str, ...], country_code: str) -> list[str]:
    """The digits a person could start typing one of these numbers with: with its country code, without it (the
    national number), with a trunk 0, and with the 00 international prefix. The national forms need the
    organisation's country code, so they apply to its own country's numbers only."""
    forms = []
    for number in numbers:
        digits = _digits(number)
        forms += [digits, "00" + digits]
        if country_code and digits.startswith(country_code):
            national = digits[len(country_code):]
            forms += [national, "0" + national]
    return forms


def caller_matcher(numbers: tuple[str, ...], is_theirs: Callable[[str | None], bool],
                   country_code: str = "") -> Callable[[object], bool]:
    """The one rule for whether saved filters (a template's, or a download's request) name a caller with `numbers`.
    An exact match is theirs when `is_theirs` says so; a starts-with prefix of at least PREFIX_DIGITS digits is theirs
    when one of their numbers starts with it, however it is written (see _written_as). A shorter prefix isn't.
    Anything that isn't a dict names no one."""
    theirs_digits = _written_as(numbers, country_code)

    def names(saved: object) -> bool:
        if not isinstance(saved, dict):
            return False
        number = saved.get("caller_number")
        if not isinstance(number, str) or not number:
            return False
        if saved.get("caller_match", "exact") == "starts_with":
            prefix = _digits(number)
            significant = len(prefix) - 2 if prefix.startswith("00") else len(prefix)  # the 00 is no digit of the number
            return significant >= PREFIX_DIGITS and any(d.startswith(prefix) for d in theirs_digits)
        return is_theirs(number)

    return names


def name_caller(db: Session, tenant_id: int, numbers: tuple[str, ...],
                is_theirs: Callable[[str | None], bool], country_code: str = "") -> list[ReportTemplate]:
    """The organisation's templates whose saved caller number names the caller (caller_matcher). Unreadable templates
    count too: the stored dict is read as it is. Every template of the organisation is looked at, whatever the order."""
    names = caller_matcher(numbers, is_theirs, country_code)
    mine = db.scalars(select(ReportTemplate).where(ReportTemplate.tenant_id == tenant_id))
    return [template for template in mine if names(template.filters)]


def delete_template(db: Session, template: ReportTemplate) -> None:
    """Every way a template is deleted comes here: its waiting downloads fail first, so a newer template given the
    same id (SQLite can reuse it) is never built in their place."""
    from backend.services.reports import exports  # here: exports builds on this module

    exports.fail_template_jobs(db, [template.id])
    db.delete(template)


def remove_with_caller_numbers(db: Session, tenant_id: int) -> int:
    """Clear history: delete every template of the organisation that saves a caller number. Returns the count."""
    mine = db.scalars(select(ReportTemplate).where(ReportTemplate.tenant_id == tenant_id))
    named = [t for t in mine if isinstance(t.filters, dict) and t.filters.get("caller_number")]
    for template in named:
        delete_template(db, template)
    return len(named)
