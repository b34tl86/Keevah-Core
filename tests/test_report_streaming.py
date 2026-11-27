import csv
import io
from datetime import datetime

from openpyxl import load_workbook
from sqlalchemy import event

from backend.models import Disposition, MemberRole
from backend.schemas.reports import ReportFilters, ReportRequest
from backend.services.reports import call_detail, exporters, messages
from backend.services.reports.call_detail import build_call_detail
from tests.conftest import make_member
from tests.report_helpers import context, freeze, report_call, scope_for
from tests.test_report_exporters import ROWS, csv_rows, sample, table

STREAMED = {"for_export": True, "streamed": True}


def flat(chunks):
    return [row for chunk in chunks for row in chunk]


def test_streamed_call_detail_has_every_row_once_in_the_screen_order(db, owner, tenant, monkeypatch):
    freeze(monkeypatch)
    monkeypatch.setattr(call_detail, "CHUNK", 3)  # ties and blanks fall on chunk edges
    for minute, name in enumerate(["Ana", None, "Bo", "Ana", None, "Cy", "Bo", "Ana"]):
        report_call(db, tenant, caller_name=name, started_at=datetime(2026, 11, 20, 9, minute))
    scope = scope_for(db, owner, tenant)
    for sort, desc in (("caller_name", False), ("caller_name", True), ("started_at", False), (None, True),
                       ("not_a_column", False)):
        req = ReportRequest(sort=sort, desc=desc)
        screen = build_call_detail(db, scope, req, context()).tables[0].rows
        streamed = flat(call_detail.stream_call_detail(db, scope, req, context(**STREAMED)))
        assert [r["started_at"] for r in streamed] == [r["started_at"] for r in screen], (sort, desc)


def test_a_streamed_file_never_sorts_by_a_column_the_viewer_cannot_sort(db, owner, tenant, monkeypatch):
    freeze(monkeypatch)
    monkeypatch.setattr(call_detail, "CHUNK", 2)
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
    for minute, (number, person) in enumerate([("+15550000333", "Cy"), ("+15550000111", "Ana"), ("+15550000222", "Bo")]):
        report_call(db, tenant, department="support", caller_id=number, put_through_to=person,
                    started_at=datetime(2026, 11, 20, 9, minute))
    for who, req in ((owner, ReportRequest(filters=ReportFilters(mask_numbers=True), sort="caller_id", desc=False)),
                     (lead, ReportRequest(sort="put_through_to", desc=False))):
        scope = scope_for(db, who, tenant)
        f = req.filters.model_copy(update={"tenant_id": tenant.id})
        assert call_detail.resolve_sort(req, f, scope) == (call_detail.SORTABLE["started_at"], True)
        newest = build_call_detail(db, scope, ReportRequest(filters=req.filters), context()).tables[0].rows
        streamed = flat(call_detail.stream_call_detail(db, scope, req, context(**STREAMED)))
        assert [r["started_at"] for r in streamed] == [r["started_at"] for r in newest], req.sort


def test_streamed_rows_are_read_1000_at_a_time_each_in_its_own_read(db, owner, tenant, monkeypatch):
    freeze(monkeypatch)
    assert call_detail.CHUNK == 1_000
    monkeypatch.setattr(call_detail, "CHUNK", 2)
    for minute in range(5):
        report_call(db, tenant, started_at=datetime(2026, 11, 20, 9, minute))
    reads, commits = [], []

    def on_read(conn, cur, sql, *a):
        if "LIMIT" in sql and "ai_summary" not in sql:
            reads.append(sql)
    event.listen(db.get_bind(), "before_cursor_execute", on_read)
    real_commit = db.commit
    monkeypatch.setattr(db, "commit", lambda: commits.append(1) or real_commit())
    try:
        chunks = list(call_detail.stream_call_detail(db, scope_for(db, owner, tenant), ReportRequest(),
                                                     context(**STREAMED)))
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", on_read)
    assert [len(c) for c in chunks] == [2, 2, 1]
    assert len(reads) == 3 and len(commits) == 3  # the short chunk ends the reading: no fourth read


def test_a_streamed_pdf_reads_and_decrypts_at_most_its_cap(db, owner, tenant, monkeypatch):
    freeze(monkeypatch)
    monkeypatch.setattr(call_detail, "CHUNK", 2)
    for minute in range(7):
        report_call(db, tenant, started_at=datetime(2026, 11, 20, 9, minute))
    decrypted, real = [], call_detail._summaries
    monkeypatch.setattr(call_detail, "_summaries", lambda db, scope, ids: decrypted.extend(ids) or real(db, scope, ids))
    rows = flat(call_detail.stream_call_detail(db, scope_for(db, owner, tenant), ReportRequest(),
                                               context(**STREAMED, row_cap=3)))
    assert len(rows) == 3 and len(decrypted) == 3


def test_streamed_messages_match_the_screen(db, owner, tenant, monkeypatch):
    freeze(monkeypatch)
    monkeypatch.setattr(call_detail, "CHUNK", 2)
    for minute in range(5):
        report_call(db, tenant, disposition=Disposition.voicemail, started_at=datetime(2026, 11, 20, 9, minute))
    scope = scope_for(db, owner, tenant)
    screen = messages.build_messages_and_missed(db, scope, ReportRequest(), context()).tables[0].rows
    assert flat(messages.stream_messages(db, scope, ReportRequest(), context(**STREAMED))) == screen


def test_streamed_files_match_the_in_memory_ones_and_stay_formula_safe(tmp_path):
    head = sample(tables=[table(rows=[])])
    out = io.StringIO()
    exporters.write_csv(head, out, iter([ROWS[:1], ROWS[1:]]), row_cap=100_000)
    assert list(csv.reader(io.StringIO(out.getvalue().removeprefix("\N{BYTE ORDER MARK}")))) == csv_rows(sample())
    with open(tmp_path / "r.xlsx", "wb") as f:
        exporters.write_xlsx(head, f, iter([ROWS[:1], ROWS[1:]]), row_cap=100_000)
    ws = load_workbook(tmp_path / "r.xlsx")["Departments"]
    assert ws["A3"].value == ROWS[1]["department"] and ws["A3"].data_type == "s"  # "=HYPERLINK(...)" stays text
    assert all(cell.data_type != "f" for row in ws.iter_rows() for cell in row)


def test_a_streamed_file_says_where_it_stops(tmp_path):
    head = sample(tables=[table(rows=[])], truncated=True)
    out = io.StringIO()
    exporters.write_csv(head, out, iter([ROWS]), row_cap=100_000)
    assert list(csv.reader(io.StringIO(out.getvalue())))[-1] == [exporters.truncated_note(100_000)]
    with open(tmp_path / "r.xlsx", "wb") as f:
        exporters.write_xlsx(head, f, iter([ROWS]), row_cap=100_000)
    ws = load_workbook(tmp_path / "r.xlsx")["Departments"]
    assert ws.cell(row=ws.max_row, column=1).value == exporters.truncated_note(100_000)
