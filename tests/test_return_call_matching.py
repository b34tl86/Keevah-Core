"""Return calls (#58): matching a caller to a missed outbound call, and what the call's config carries."""
from datetime import datetime, timedelta

import pytest

from backend.config import settings
from backend.database import utcnow
from backend.models import CallBlockEntry, OutboundCall
from backend.services import call_blocking, return_calls
from backend.services.return_calls import describe_at, describe_when

SECRET = {"X-Internal-Secret": settings.internal_api_secret}
NOW = datetime(2026, 12, 4, 10, 0)
NUMBER = "+971501234567"


def hours(n):
    return timedelta(hours=n)


@pytest.fixture(autouse=True)
def _setup(tenant, db):
    tenant.country_code, tenant.time_zone, tenant.return_calls_enabled = "971", "Asia/Dubai", True
    db.commit()


def _outbound(db, tenant, extension, number, *, ago, answered=False, now=NOW):
    n = db.query(OutboundCall).count()
    db.add(OutboundCall(tenant_id=tenant.id, extension=extension, number_e164=number, started_at=now - ago,
                        answered=answered, pbx_call_id=f"p{n}"))
    db.commit()


def test_a_missed_call_in_the_window_matches_with_the_extension(db, tenant):
    _outbound(db, tenant, "201", NUMBER, ago=hours(22))  # 16:00 in Dubai, the day before
    assert return_calls.match(db, tenant, "0501234567", NOW) == {
        "extension": "201", "when": "yesterday afternoon", "at": "yesterday at 4:00 pm", "several": False}


def test_the_window_is_the_organisations_choice(db, tenant):
    _outbound(db, tenant, "201", NUMBER, ago=hours(30))
    tenant.return_calls_window_hours = 48
    assert return_calls.match(db, tenant, NUMBER, NOW)["extension"] == "201"
    tenant.return_calls_window_hours = 24
    assert return_calls.match(db, tenant, NUMBER, NOW) is None


def test_a_call_older_than_72_hours_never_matches(db, tenant):
    _outbound(db, tenant, "201", NUMBER, ago=hours(73))
    tenant.return_calls_window_hours = 72
    assert return_calls.match(db, tenant, NUMBER, NOW) is None


def test_answered_calls_never_match(db, tenant):
    _outbound(db, tenant, "201", NUMBER, ago=hours(2), answered=True)
    assert return_calls.match(db, tenant, NUMBER, NOW) is None


def test_exact_e164_only(db, tenant):
    _outbound(db, tenant, "201", NUMBER, ago=hours(2))
    assert return_calls.match(db, tenant, "0501234568", NOW) is None
    assert return_calls.match(db, tenant, "+441501234567", NOW) is None


def test_another_organisations_rows_never_match(db, tenant):
    from tests.conftest import make_tenant
    other = make_tenant(db, "Other Ltd", "other")
    _outbound(db, other, "201", NUMBER, ago=hours(2))
    assert return_calls.match(db, tenant, NUMBER, NOW) is None


def test_the_newest_colleague_is_offered_and_several_is_set(db, tenant):
    _outbound(db, tenant, "202", NUMBER, ago=hours(30))
    _outbound(db, tenant, "201", NUMBER, ago=hours(2))
    found = return_calls.match(db, tenant, NUMBER, NOW)
    assert found["extension"] == "201" and found["several"] is True


def test_the_same_colleague_twice_is_not_several(db, tenant):
    _outbound(db, tenant, "201", NUMBER, ago=hours(30))
    _outbound(db, tenant, "201", NUMBER, ago=hours(2))
    assert return_calls.match(db, tenant, NUMBER, NOW)["several"] is False


def test_an_extension_that_is_not_digits_is_never_offered(db, tenant):
    _outbound(db, tenant, "20 1", NUMBER, ago=hours(2))
    assert return_calls.match(db, tenant, NUMBER, NOW) is None


def test_no_return_call_for_hidden_staff_or_blocked_callers(db, tenant):
    _outbound(db, tenant, "201", NUMBER, ago=hours(2))
    _outbound(db, tenant, "201", "+971551112222", ago=hours(2))
    tenant.staff_directory = [{"name": "Sam Staff", "extension": "0551112222"}]
    key, label = call_blocking.parse_entry(NUMBER, "number")
    db.add(CallBlockEntry(tenant_id=tenant.id, list="block", kind="number", value=key, label=label))
    db.commit()
    for caller in (None, "anonymous", "201", "0551112222", NUMBER):
        assert return_calls.match(db, tenant, caller, NOW) is None, caller


def test_switched_off_means_none(db, tenant):
    _outbound(db, tenant, "201", NUMBER, ago=hours(2))
    tenant.return_calls_enabled = False
    assert return_calls.match(db, tenant, NUMBER, NOW) is None


def test_when_reads_the_organisations_day(tenant):
    assert describe_when(datetime(2026, 12, 4, 5, 0), tenant, NOW) == "this morning"  # 09:00 Dubai
    assert describe_when(datetime(2026, 12, 3, 9, 0), tenant, NOW) == "yesterday afternoon"  # 13:00
    assert describe_when(datetime(2026, 12, 1, 14, 0), tenant, NOW) == "on Tuesday evening"  # 18:00


def test_at_gives_the_colleague_the_exact_time_on_the_organisations_clock(tenant):
    assert describe_at(datetime(2026, 12, 4, 5, 0), tenant, NOW) == "today at 9:00 am"  # 09:00 Dubai
    assert describe_at(datetime(2026, 12, 3, 10, 20), tenant, NOW) == "yesterday at 2:20 pm"
    assert describe_at(datetime(2026, 12, 1, 20, 5), tenant, NOW) == "on Wednesday at 12:05 am"  # past midnight
    assert describe_at(datetime(2026, 12, 4, 8, 0), tenant, NOW) == "today at 12:00 pm"


def test_the_call_config_carries_return_call(client, db, tenant):
    _outbound(db, tenant, "201", NUMBER, ago=timedelta(minutes=5), now=utcnow())  # the route reads the real clock
    body = client.get(f"/internal/config/{tenant.id}?caller=0501234567", headers=SECRET).json()
    assert body["return_call"]["extension"] == "201" and body["return_call"]["several"] is False
    assert client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()["return_call"] is None


def test_a_failed_return_call_lookup_never_costs_the_call_its_settings(client, tenant, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("database is down")

    monkeypatch.setattr(return_calls, "match", boom)
    response = client.get(f"/internal/config/{tenant.id}?caller=0501234567", headers=SECRET)
    assert response.status_code == 200 and response.json()["return_call"] is None


def _call(db, tenant, *, ago, **fields):
    from tests.conftest import make_call_log
    return make_call_log(db, tenant, caller_e164=NUMBER, return_call_matched=True, started_at=NOW - ago, **fields)


@pytest.mark.parametrize("record", [{"extension": "201", "confirmed": True, "outcome": None},
                                    {"extension": "201", "confirmed": False, "outcome": "put_through"},
                                    {"extension": "201", "confirmed": True, "outcome": "message"}])
def test_a_missed_call_before_a_dealt_with_return_call_no_longer_matches(db, tenant, record):
    _outbound(db, tenant, "201", NUMBER, ago=hours(5))
    _call(db, tenant, ago=hours(3), return_call=record)
    assert return_calls.match(db, tenant, NUMBER, NOW) is None


def test_a_later_missed_call_still_matches(db, tenant):
    _outbound(db, tenant, "201", NUMBER, ago=hours(5))
    _call(db, tenant, ago=hours(3), return_call={"extension": "201", "confirmed": True, "outcome": "put_through"})
    _outbound(db, tenant, "202", NUMBER, ago=hours(1))
    found = return_calls.match(db, tenant, NUMBER, NOW)
    assert found["extension"] == "202" and found["several"] is False


def test_a_declined_or_unasked_match_does_not_use_the_missed_call_up(db, tenant):
    _outbound(db, tenant, "201", NUMBER, ago=hours(5))
    _call(db, tenant, ago=hours(3), return_call={"extension": "201", "confirmed": False, "outcome": None})
    assert return_calls.match(db, tenant, NUMBER, NOW)["extension"] == "201"


def test_another_organisations_return_call_does_not_use_it_up(db, tenant):
    from tests.conftest import make_tenant
    other = make_tenant(db, "Other Ltd", "other")
    _outbound(db, tenant, "201", NUMBER, ago=hours(5))
    _call(db, other, ago=hours(3), return_call={"extension": "201", "confirmed": True, "outcome": "put_through"})
    assert return_calls.match(db, tenant, NUMBER, NOW)["extension"] == "201"
