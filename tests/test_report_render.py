import csv
import dataclasses
import io
import os
import stat
from datetime import datetime

import pytest
from sqlalchemy.orm import object_session, sessionmaker

from backend.models import Disposition, MemberRole, Role
from backend.schemas.reports import ReportFilters, ReportRequest
from backend.services import roles
from backend.services.reports import exporters, exports, render, templates
from backend.services.reports.registry import REPORTS
from tests.conftest import make_member, make_tenant
from tests.report_helpers import context, freeze, make_template, numbers_ready, report_call, scope_for


def test_the_report_context_is_built_outside_the_router(db, owner, tenant):
    tenant.time_zone = "Asia/Dubai"
    db.commit()
    ctx = render.report_context(db, scope_for(db, owner, tenant), for_export=True)
    assert (ctx.organisation, ctx.time_zone, ctx.departments, ctx.organisation_count, ctx.for_export) == \
        ("Test Corp", "Asia/Dubai", ("billing", "support"), None, True)
    assert (ctx.row_cap, ctx.streamed) == (None, False)


def test_count_rows_counts_what_each_download_would_read(db, owner, tenant, monkeypatch):
    freeze(monkeypatch)
    for outcome in (Disposition.voicemail, Disposition.abandoned, Disposition.transferred):
        report_call(db, tenant, disposition=outcome)
    report_call(db, tenant, spam_reason="no_speech", transfer_attempts=[  # one likely spam call and one dial-out
        {"person": "Sara Ali", "style": "cold", "outcome": "put_through", "dialled": "+971501234567"}])
    numbers_ready(db)  # all four from +15550001111: one repeat caller; Caller history with no number lists none
    scope, ctx = scope_for(db, owner, tenant), context(for_export=True)
    assert {key: render.count_rows(db, scope, r, ReportRequest(), ctx) for key, r in REPORTS.items()} == {
        "department_summary": 4, "messages_and_missed": 2, "put_through": 4, "call_detail": 4, "period_summary": 4,
        "peak_hours": 4, "top_callers": 1, "caller_history": 0, "spam_and_blocked": 1, "staff_dial_out": 1}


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


def spec_of(user, tenant, fmt="csv", **request):
    """Call detail for `user` in `tenant`, with the fingerprint of their access now."""
    scope = scope_for(object_session(user), user, tenant)
    return render.RenderSpec(
        tenant_id=tenant.id, user_id=user.id, membership_id=scope.membership_id, report_key="call_detail",
        template_id=None, request_json=ReportRequest(**request).model_dump_json(), fmt=fmt,
        row_cap=render.row_cap_for(fmt), epoch=0, mask_forced=False, fingerprint=exports.scope_fingerprint(scope))


def read_csv(path):
    return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"))))


def test_render_builds_in_the_requesters_access_now(db, tenant, tmp_path, monkeypatch):
    freeze(monkeypatch)
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["billing", "support"])
    report_call(db, tenant, department="billing", caller_id="+15550001111")
    report_call(db, tenant, department="support", caller_id="+15550002222")
    lead.memberships[0].departments = ["support"]  # narrowed before the build; spec_of fingerprints it as claimed
    db.commit()
    out = tmp_path / "f.csv"
    assert render.render_in(db, spec_of(lead, tenant), out) == render.RenderOutcome(rows=1, truncated=False)
    assert [r["Caller number"] for r in read_csv(out)] == ["'+15550002222"]
    readers = Role(tenant_id=tenant.id, name="Report readers", caps=["reports.view", "reports.export"], is_builtin=False)
    db.add(readers); db.flush(); roles.assign(lead.memberships[0], readers); db.commit()
    render.render_in(db, spec_of(lead, tenant), out)
    assert "Summary" not in read_csv(out)[0]  # S1: no calls.view, no summaries


@pytest.mark.parametrize("gone", ["account_off", "membership_off", "export_off", "organisation_off",
                                  "operator_off", "operator_organisation_off", "membership_replaced"])
def test_render_refuses_when_the_account_organisation_or_capability_has_gone(db, tenant, super_admin, tmp_path, gone):
    manager = make_member(db, tenant, "m@test.com", MemberRole.manager)
    person = super_admin if gone.startswith("operator") else manager
    spec = spec_of(person, tenant)
    match gone:
        case "account_off": manager.is_active = False
        case "membership_off": manager.memberships[0].is_active = False
        case "export_off": manager.memberships[0].can_export = False
        case "organisation_off" | "operator_organisation_off": tenant.is_active = False
        case "operator_off": super_admin.is_active = False
        case "membership_replaced": spec = dataclasses.replace(spec, membership_id=spec.membership_id + 1000)
    db.commit()
    with pytest.raises(render.AccessChanged):
        render.render_in(db, spec, tmp_path / "f.csv")
    assert list(tmp_path.iterdir()) == []  # neither the file nor its .part


def test_render_refuses_access_widened_after_the_claim(db, tenant, tmp_path, monkeypatch):
    freeze(monkeypatch)
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
    report_call(db, tenant, department="billing")
    spec = spec_of(lead, tenant)  # the fingerprint the download will be checked against
    lead.memberships[0].departments = ["billing", "support"]; db.commit()  # widened after the claim
    with pytest.raises(render.AccessChanged):
        render.render_in(db, spec, tmp_path / "f.csv")
    assert list(tmp_path.iterdir()) == []


def test_render_with_masking_forced_never_sorts_by_caller_number(db, tenant, owner, tmp_path, monkeypatch):
    freeze(monkeypatch)  # Project 3 relies on this path
    for minute, number in enumerate(["+15550000111", "+15550000222", "+15550000333"]):
        report_call(db, tenant, caller_id=number, started_at=datetime(2026, 11, 20, 9, minute))
    spec = dataclasses.replace(spec_of(owner, tenant, sort="caller_id", desc=False), mask_forced=True)
    render.render_in(db, spec, tmp_path / "f.csv")
    assert [r["Caller number"] for r in read_csv(tmp_path / "f.csv")] == ["•••333", "•••222", "•••111"]  # newest first


def test_render_takes_the_organisation_from_the_job_not_the_saved_filters(db, tenant, owner, tmp_path, monkeypatch):
    freeze(monkeypatch)
    bluebay = make_tenant(db, "Bluebay", "bluebay")
    report_call(db, tenant, caller_id="+15550001111")
    report_call(db, bluebay, caller_id="+447700900123")
    spec = spec_of(owner, tenant, filters={"tenant_id": bluebay.id})
    render.render_in(db, spec, tmp_path / "f.csv")
    assert [r["Caller number"] for r in read_csv(tmp_path / "f.csv")] == ["'+15550001111"]


def test_render_masks_numbers_when_told_to(db, tenant, owner, tmp_path, monkeypatch):
    freeze(monkeypatch)
    report_call(db, tenant, caller_id="+15550001111")
    render.render_in(db, dataclasses.replace(spec_of(owner, tenant), mask_forced=True), tmp_path / "f.csv")
    assert read_csv(tmp_path / "f.csv")[0]["Caller number"] == "•••111"


@pytest.mark.parametrize("fmt, writer", [("csv", "write_csv"), ("xlsx", "write_xlsx"), ("pdf", "to_pdf")])
def test_render_writes_a_part_file_then_renames_it(db, tenant, owner, tmp_path, monkeypatch, fmt, writer):
    freeze(monkeypatch)
    report_call(db, tenant)
    out = tmp_path / f"f.{fmt}"

    def fail_halfway(*args, **kwargs):
        assert (tmp_path / f"f.{fmt}.part").exists() and not out.exists()
        raise OSError("disk full")
    monkeypatch.setattr(render.exporters, writer, fail_halfway)
    with pytest.raises(OSError):
        render.render_in(db, spec_of(owner, tenant, fmt), out)
    assert list(tmp_path.iterdir()) == []
    monkeypatch.undo(); freeze(monkeypatch)
    render.render_in(db, spec_of(owner, tenant, fmt), out)
    assert [p.name for p in tmp_path.iterdir()] == [f"f.{fmt}"]
    if os.name == "posix":
        assert stat.S_IMODE(out.stat().st_mode) == 0o600


def test_render_to_file_opens_its_own_session(engine, db, tenant, owner, tmp_path, monkeypatch):
    freeze(monkeypatch)
    report_call(db, tenant)
    monkeypatch.setattr(render, "SessionLocal", sessionmaker(bind=engine))
    assert render.render_to_file(spec_of(owner, tenant), tmp_path / "f.csv").rows == 1


def test_pdf_jobs_stop_at_the_pdf_cap_and_spreadsheets_at_100000():
    assert (render.row_cap_for("pdf"), render.row_cap_for("xlsx"), render.row_cap_for("csv")) == (5_000, 100_000, 100_000)


def template_spec(user, tenant, template, **request):
    return dataclasses.replace(spec_of(user, tenant, **request), template_id=template.id)


def test_a_template_job_rebuilds_through_the_template_in_the_requesters_access_now(db, tenant, owner, tmp_path, monkeypatch):
    freeze(monkeypatch)
    report_call(db, tenant, department="billing", caller_id="+15550001111")
    report_call(db, tenant, department="support", caller_id="+15550002222")
    template = make_template(db, owner, tenant, filters={"departments": ["support"]})
    render.render_in(db, template_spec(owner, tenant, template), tmp_path / "f.csv")
    assert [r["Caller number"] for r in read_csv(tmp_path / "f.csv")] == ["'+15550002222"]


def test_a_template_job_fails_with_the_refusal_and_never_widens(db, tenant, owner, tmp_path, monkeypatch):
    freeze(monkeypatch)
    report_call(db, tenant)
    template = make_template(db, owner, tenant, filters={"departments": ["gone"]})
    with pytest.raises(templates.MissingDepartment) as refused:
        render.render_in(db, template_spec(owner, tenant, template), tmp_path / "f.csv")
    assert refused.value.detail == templates.MISSING_DEPARTMENT
    assert list(tmp_path.iterdir()) == []


def test_a_template_job_whose_template_is_gone_fails_and_never_falls_back(db, tenant, owner, tmp_path, monkeypatch):
    freeze(monkeypatch)
    report_call(db, tenant)
    template = make_template(db, owner, tenant)
    spec = template_spec(owner, tenant, template)
    db.delete(template); db.commit()
    with pytest.raises(render.AccessChanged):
        render.render_in(db, spec, tmp_path / "f.csv")
    bluebay = make_tenant(db, "Bluebay", "bluebay")
    theirs = make_template(db, owner, tenant, name="x")
    theirs.tenant_id = bluebay.id; db.commit()  # an id that belongs to another organisation is "not found" too
    with pytest.raises(render.AccessChanged):
        render.render_in(db, dataclasses.replace(spec, template_id=theirs.id), tmp_path / "f.csv")
    assert list(tmp_path.iterdir()) == []


def test_a_template_job_keeps_the_days_it_was_asked_for(db, tenant, owner, tmp_path, monkeypatch):
    freeze(monkeypatch)  # Tue 24 Nov 2026: the template's "last 7 days" would be 18-24 Nov
    report_call(db, tenant, caller_id="+15550001111")  # 20 Nov
    report_call(db, tenant, caller_id="+15550002222", started_at=datetime(2026, 10, 20, 10, 0))
    template = make_template(db, owner, tenant)
    asked = ReportFilters(range="custom", date_from=datetime(2026, 10, 20).date(), date_to=datetime(2026, 10, 20).date())
    render.render_in(db, template_spec(owner, tenant, template, filters=asked), tmp_path / "f.csv")
    assert [r["Caller number"] for r in read_csv(tmp_path / "f.csv")] == ["'+15550002222"]  # decision 2


def test_a_template_job_whose_id_now_names_another_report_fails(db, tenant, owner, tmp_path, monkeypatch):
    freeze(monkeypatch)
    report_call(db, tenant)
    template = make_template(db, owner, tenant, report_key="department_summary")  # a reused id, another report
    with pytest.raises(render.AccessChanged):
        render.render_in(db, template_spec(owner, tenant, template), tmp_path / "f.csv")
    assert list(tmp_path.iterdir()) == []


# --- Project 4, Task 7: the same rules for a background download (F7: the spec is made after the change, so its
# fingerprint matches and only the runnable rule can refuse)
def _without_calls_view(db, tenant, user):
    from backend.permissions import Cap
    from tests.test_roles import custom_role

    roles.assign(user.memberships[0], custom_role(db, tenant, "Reader", Cap.REPORTS_VIEW, Cap.REPORTS_EXPORT))
    db.commit()


def test_render_refused_when_requester_lost_calls_view(db, tenant, owner, tmp_path):
    _without_calls_view(db, tenant, owner)
    spec = dataclasses.replace(spec_of(owner, tenant), report_key="top_callers")
    with pytest.raises(render.AccessChanged):
        render.render_in(db, spec, tmp_path / "f.csv")
    assert not (tmp_path / "f.csv").exists()


def test_render_of_a_report_they_still_may_run_builds_after_losing_calls_view(db, tenant, owner, tmp_path):
    _without_calls_view(db, tenant, owner)
    assert render.render_in(db, spec_of(owner, tenant), tmp_path / "f.csv").rows == 0  # Call detail: no needs


def test_render_refuses_a_caller_history_with_no_readable_number(db, tenant, owner, tmp_path):
    spec = dataclasses.replace(spec_of(owner, tenant, filters=ReportFilters(caller_number="anonymous")),
                               report_key="caller_history")
    with pytest.raises(render.AccessChanged):
        render.render_in(db, spec, tmp_path / "f.csv")


def test_render_of_a_caller_history_returns_its_caller_ref(db, tenant, owner, tmp_path, monkeypatch):
    from backend.services import caller_data

    freeze(monkeypatch)
    report_call(db, tenant, caller_id="+15550001111")
    numbers_ready(db)
    spec = dataclasses.replace(spec_of(owner, tenant, filters=ReportFilters(caller_number="+1 555 000 1111")),
                               report_key="caller_history")
    outcome = render.render_in(db, spec, tmp_path / "f.csv")
    assert (outcome.rows, outcome.caller_ref) == (1, caller_data.caller_ref(tenant.id, "+15550001111"))
    assert render.render_in(db, spec_of(owner, tenant), tmp_path / "g.csv").caller_ref is None


def test_number_list_download_never_becomes_a_background_job(owner_client, db, tenant, monkeypatch):
    from sqlalchemy import func, select

    from backend.models import ReportExport
    from backend.services.reports.registry import LIST_TOO_BIG_TO_QUEUE
    from tests.test_reports_router import CSRF, DAY

    report_call(db, tenant, caller_id="+15550001111", started_at=datetime(2026, 10, 20, 10))
    numbers_ready(db)
    monkeypatch.setattr(exports, "BACKGROUND_FROM", 1)
    resp = owner_client.post("/api/reports/call_detail/export", headers=CSRF, json={
        "filters": {**DAY, "number_list": ["+15550001111"]}, "format": "csv"})
    assert (resp.status_code, resp.json()["detail"]) == (422, LIST_TOO_BIG_TO_QUEUE)
    assert db.scalar(select(func.count()).select_from(ReportExport)) == 0
