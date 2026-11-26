"""What a download's audit line keeps of its filters (S6): an allowlist, so typed caller data never reaches the log.

A field in KEPT is recorded as given; the caller number masked (or just "used" when it has no digit); people and
departments only when they are the organisation's own, the rest only counted; a list in COUNTED as its length; any
other field, one nobody has listed yet, only as used. Later report filters are recorded as used until they are added
to KEPT or COUNTED on purpose.
"""
from backend.schemas.reports import ReportFilters
from backend.services.reports.filters import mask_number

KEPT = frozenset({
    "range", "date_from", "date_to", "hours", "outcomes", "caller_match", "callers", "include_test", "returned",
    "min_seconds", "max_seconds", "needs_attention", "flagged", "spam", "mask_numbers", "tenant_id",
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
    used = filters.model_dump(mode="json", exclude_defaults=True)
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
