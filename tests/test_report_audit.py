from datetime import date

from backend.schemas.reports import ReportFilters
from backend.services.reports.audit import audit_filters


class Later(ReportFilters):
    """The shape Project 4 adds: free-text searches and a number list, plus a filter nobody has listed yet."""
    caller_name: str | None = None
    caller_company: str | None = None
    caller_reference: str | None = None
    number_list: list[str] = []
    notes: str | None = None


def test_audit_filters_is_an_allowlist():
    f = Later(range="custom", date_from=date(2026, 11, 1), date_to=date(2026, 11, 2), departments=["support"],
              people=["Omar Haddad"], outcomes=["voicemail"], caller_number="+971505550101",
              caller_match="starts_with", min_seconds=60, mask_numbers=True, tenant_id=3, caller_name="Ahmed Ali",
              caller_company="Harbourline", caller_reference="INV-1", number_list=["+15550001111"] * 3,
              notes="secret")
    known = {"known_people": frozenset({"Omar Haddad"}), "known_departments": frozenset({"support"})}
    assert audit_filters(f, **known) == {
        "range": "custom", "date_from": "2026-11-01", "date_to": "2026-11-02", "departments": ["support"],
        "people": ["Omar Haddad"], "outcomes": ["voicemail"], "caller_number": "•••101",
        "caller_match": "starts_with", "min_seconds": 60, "mask_numbers": True, "tenant_id": 3,
        "caller_name": True, "caller_company": True, "caller_reference": True, "number_list": 3, "notes": True}
    assert audit_filters(ReportFilters()) == {}
    typed = ReportFilters(people=["Omar Haddad", "Ahmed Ali"], departments=["Ahmed Ali"], caller_number="Ahmed Ali")
    assert audit_filters(typed, **known) == {"people": ["Omar Haddad"], "people_unknown": 1, "departments": [],
                                             "departments_unknown": 1, "caller_number": True}
    assert audit_filters(typed)["people_unknown"] == 2  # no known names given: only counts
