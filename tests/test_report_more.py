from datetime import date, datetime

import pytest

from backend.models import Disposition
from backend.schemas.reports import ReportFilters, ReportRequest
from backend.services.reports.registry import REPORTS
from tests.report_helpers import context, freeze, report_call, scope_for


@pytest.fixture(autouse=True)
def _frozen(monkeypatch):
    freeze(monkeypatch)  # Tue 24 Nov 2026, 08:00 UTC


def run(db, scope, key, ctx=None, page=1, **filters):
    return REPORTS[key].build(db, scope, ReportRequest(filters=ReportFilters(**filters), page=page), ctx or context())


def rows(result, i=0):
    return {r[next(iter(r))]: r for r in result.tables[i].rows}


def test_period_summary_by_day_counts_outcomes_and_compares_with_the_day_before(db, owner, tenant):
    for day, outcome in ((19, Disposition.completed), (20, Disposition.completed), (20, Disposition.voicemail),
                         (17, Disposition.completed)):
        report_call(db, tenant, started_at=datetime(2026, 11, day, 10), disposition=outcome)
    result = run(db, scope_for(db, owner, tenant), "period_summary", range="custom",
                 date_from=date(2026, 11, 19), date_to=date(2026, 11, 20))
    by = rows(result)
    assert [r["period"] for r in result.tables[0].rows] == ["19 Nov 2026", "20 Nov 2026"]
    assert (by["20 Nov 2026"]["total"], by["20 Nov 2026"]["voicemail"]) == (2, 1)
    assert by["19 Nov 2026"]["change"] == "↑ 1 call on the day before"  # the 18th had none; the 17th isn't read
    assert by["20 Nov 2026"]["change"] == "↑ 1 call on the day before"
    assert result.tables[0].total["total"] == 3 and result.chips[1] == "Totals by day"


def test_period_summary_weeks_are_cut_at_the_dates_and_compare_like_for_like(db, owner, tenant):
    report_call(db, tenant, started_at=datetime(2026, 11, 11, 10))  # before any span read
    report_call(db, tenant, started_at=datetime(2026, 11, 16, 10))  # in 13–17 Nov, the 5 days before 18–22 Nov
    report_call(db, tenant, started_at=datetime(2026, 11, 18, 10))
    report_call(db, tenant, started_at=datetime(2026, 11, 24, 7))  # today, before 08:00
    result = run(db, scope_for(db, owner, tenant), "period_summary", range="custom", date_from=date(2026, 11, 18),
                 date_to=date(2026, 11, 24), period_by="week")
    assert [r["period"] for r in result.tables[0].rows] == ["18–22 Nov 2026", "23–24 Nov 2026"]
    assert result.tables[0].rows[0]["change"] == "Same as the 5 days before"  # 1 call against 1 (the 16th)
    # 23–24 Nov runs to today: compared with 21 Nov 00:00 – 22 Nov 08:00, which had none.
    assert result.tables[0].rows[1]["change"] == "↑ 1 call on the 2 days before by this time"
    assert result.subtitle == "Calls by week" and result.tables[0].title == "By week"


def test_period_summary_marks_purged_periods(db, owner, tenant):
    tenant.retention_days = 3  # cut-off: 21 Nov 08:00 UTC
    db.commit()
    report_call(db, tenant, started_at=datetime(2026, 11, 22, 10))
    result = run(db, scope_for(db, owner, tenant), "period_summary")  # last 7 days, by day
    by = rows(result)
    assert all(by[d]["total"] is None and by[d]["change"] == "Not kept"
               for d in ("18 Nov 2026", "19 Nov 2026", "20 Nov 2026", "21 Nov 2026"))  # 21st starts before the cut-off
    assert by["22 Nov 2026"]["total"] == 1 and by["22 Nov 2026"]["change"] is None  # compared with a day not kept
    assert (by["23 Nov 2026"]["total"], by["23 Nov 2026"]["change"]) == (0, "↓ 1 call on the day before")  # a real 0
    assert result.tables[0].total["total"] == 1


def test_period_summary_months_are_named_and_cut_months_use_their_dates(db, owner, tenant):
    report_call(db, tenant, started_at=datetime(2026, 10, 20, 10))
    result = run(db, scope_for(db, owner, tenant), "period_summary", range="custom", date_from=date(2026, 10, 1),
                 date_to=date(2026, 11, 24), period_by="month")
    assert [r["period"] for r in result.tables[0].rows] == ["Oct 2026", "1–24 Nov 2026"]
    assert result.bars.title == "Outcomes by month" and [r.label for r in result.bars.rows] == ["Oct 2026",
                                                                                              "1–24 Nov 2026"]


def test_period_summary_has_no_stat_cards_and_no_calls_gives_zero_rows(db, owner, tenant):
    result = run(db, scope_for(db, owner, tenant), "period_summary")
    assert result.cards == [] and len(result.tables[0].rows) == 7
    assert result.tables[0].total["total"] == 0 and result.tables[0].total["average_seconds"] is None


def test_peak_hours_counts_by_local_weekday_and_hour(db, owner, tenant):
    report_call(db, tenant, started_at=datetime(2026, 11, 20, 6, 30))  # Fri 10:30 in Dubai
    report_call(db, tenant, started_at=datetime(2026, 11, 20, 6, 45))
    report_call(db, tenant, started_at=datetime(2026, 11, 23, 5, 0))  # Mon 09:00 in Dubai
    result = run(db, scope_for(db, owner, tenant), "peak_hours", ctx=context(time_zone="Asia/Dubai"))
    by = rows(result)
    assert list(by) == ["09:00", "10:00"] and (by["10:00"]["fri"], by["09:00"]["mon"]) == (2, 1)
    assert result.tables[0].total == {"hour": "Total", "mon": 1, "tue": 0, "wed": 0, "thu": 0, "fri": 2, "sat": 0,
                                      "sun": 0, "total": 3}
    assert result.heatmap.columns == ["09:00", "10:00"] and result.heatmap.values[4] == [0, 2]
    assert result.cards == [] and result.subtitle == "Calls by weekday and hour"


def test_peak_hours_with_no_calls_has_no_heatmap_and_no_rows(db, owner, tenant):
    result = run(db, scope_for(db, owner, tenant), "peak_hours")
    assert result.heatmap is None and result.tables[0].rows == [] and result.tables[0].total["total"] == 0
