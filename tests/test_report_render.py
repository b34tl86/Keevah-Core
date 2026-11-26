from datetime import datetime

from backend.models import Disposition, MemberRole
from backend.schemas.reports import ReportFilters, ReportRequest
from backend.services.reports import exporters, render
from backend.services.reports.registry import REPORTS
from tests.conftest import make_member
from tests.report_helpers import context, freeze, report_call, scope_for


def test_the_report_context_is_built_outside_the_router(db, owner, tenant):
    tenant.time_zone = "Asia/Dubai"
    db.commit()
    ctx = render.report_context(db, scope_for(db, owner, tenant), for_export=True)
    assert (ctx.organisation, ctx.time_zone, ctx.departments, ctx.organisation_count, ctx.for_export) == \
        ("Test Corp", "Asia/Dubai", ("billing", "support"), None, True)
    assert (ctx.row_cap, ctx.streamed) == (None, False)


def test_count_rows_counts_what_each_download_would_read(db, owner, tenant, monkeypatch):
    freeze(monkeypatch)
    for outcome in (Disposition.voicemail, Disposition.abandoned, Disposition.completed, Disposition.transferred):
        report_call(db, tenant, disposition=outcome)
    scope, ctx = scope_for(db, owner, tenant), context(for_export=True)
    assert {key: render.count_rows(db, scope, r, ReportRequest(), ctx) for key, r in REPORTS.items()} == {
        "department_summary": 4, "messages_and_missed": 2, "put_through": 4, "call_detail": 4}


def test_count_rows_stays_inside_the_viewers_departments(db, tenant, monkeypatch):
    freeze(monkeypatch)
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
    report_call(db, tenant, department="billing")
    report_call(db, tenant, department="support", put_through_to="Sara Ali")
    scope = scope_for(db, lead, tenant)
    ctx = context(for_export=True, people_departments={"Sara Ali": "billing"})
    assert render.count_rows(db, scope, REPORTS["call_detail"], ReportRequest(), ctx) == 1
    # a person from another department: narrowed to nobody, so nothing is counted (Project 0's NOBODY)
    asked = ReportRequest(filters=ReportFilters(people=["Sara Ali"]))
    assert render.count_rows(db, scope, REPORTS["call_detail"], asked, ctx) == 0


def test_download_file_names_are_the_report_key_and_a_time():
    assert render.file_name("call_detail", datetime(2026, 10, 20, 9, 30), "xlsx") == "call-detail-20261020-093000.xlsx"


def test_the_caps_and_the_note_that_names_them():
    assert (exporters.EXPORT_ROW_LIMIT, exporters.PDF_ROW_LIMIT) == (100_000, 5_000)
    assert exporters.truncated_note(5_000) == "This download stops at 5,000 rows. Narrow the filters to get the rest."
