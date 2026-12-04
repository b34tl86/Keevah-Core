"""What a download's audit line keeps of its filters (S6): an allowlist, so typed caller data never reaches the log.

A field in KEPT is recorded as given; the caller number masked (or just "used" when it has no digit); people and
departments only when they are the organisation's own, the rest only counted; a list in COUNTED as its length; any
other field, one nobody has listed yet, only as used. Later report filters are recorded as used until they are added
to KEPT or COUNTED on purpose.
"""
from typing import TYPE_CHECKING

from backend.schemas.reports import ReportFilters
from backend.services.reports.filters import NO_DEPARTMENT, mask_number, scoped_filters

if TYPE_CHECKING:
    from backend.schemas.report_builder import CustomDefinition
    from backend.services.reports.registry import ReportContext
    from backend.services.scope import OrgScope

KEPT = frozenset({
    "range", "date_from", "date_to", "hours", "outcomes", "caller_match", "callers", "include_test", "returned",
    "min_seconds", "max_seconds", "needs_attention", "flagged", "spam", "mask_numbers", "tenant_id",
    "min_wait_seconds", "max_wait_seconds", "time_from", "time_to", "period_by",
})
COUNTED = frozenset({"number_list"})


def _known(used: dict, field: str, known: frozenset[str], out: dict) -> None:
    given = used[field]
    out[field] = [v for v in given if v in known]
    if len(given) > len(out[field]):
        out[f"{field}_unknown"] = len(given) - len(out[field])


def audit_filters(filters: ReportFilters, *, known_people: frozenset[str] = frozenset(),
                  known_departments: frozenset[str] = frozenset()) -> dict:
    """The filters a download used, as the audit log keeps them."""
    used = filters.model_copy(update={"number_list": []}).model_dump(mode="json", exclude_defaults=True)
    if filters.number_list:  # never in a dump (the schema refuses), so read from the attribute
        used["number_list"] = filters.number_list
    out: dict = {}
    for field, value in used.items():
        if field in KEPT:
            out[field] = value
        elif field == "caller_number":
            out[field] = mask_number(value) if any(c.isdecimal() for c in value) else True
        elif field == "people":
            _known(used, field, known_people, out)
        elif field == "departments":
            _known(used, field, known_departments, out)
        elif field in COUNTED:
            out[field] = len(value)
        else:
            out[field] = True
    return out


def scoped_audit_filters(filters: ReportFilters, scope: "OrgScope", ctx: "ReportContext") -> dict:
    """audit_filters for a download as the viewer's access narrows it. The one place a download's audit line gets its
    filters, for the file made at once and the background job alike."""
    return audit_filters(scoped_filters(filters, scope, ctx.people_departments),
                         known_people=frozenset(ctx.people_departments),
                         known_departments=frozenset(ctx.department_labels) | {NO_DEPARTMENT})


def audit_definition(definition: "CustomDefinition") -> dict:
    """What an audit line keeps of a custom report's definition (S6): its columns' field keys in order and its shape.
    Never a column's label, which a person typed."""
    return {"columns": [c.field for c in definition.columns], "group_by": definition.group_by,
            "layout": definition.layout, "chart": definition.chart}
