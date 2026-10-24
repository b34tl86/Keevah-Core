"""Opening hours: is the office open right now in the organisation's own time zone, and when does it reopen?"""
from datetime import UTC, datetime

from telephony.hours import office_note, office_status

WEEKDAYS_9_TO_6 = {d: [["09:00", "18:00"]] for d in ("sun", "mon", "tue", "wed", "thu")}  # a Dubai working week


def at(iso: str) -> datetime:
    return datetime.fromisoformat(iso).replace(tzinfo=UTC)


def test_no_hours_means_always_open():
    status = office_status(None, "Asia/Dubai", at("2026-10-24T03:00"))
    assert status.open is True and status.reopens is None


def test_open_and_closed_are_judged_in_the_organisations_time_zone():
    # 05:30 UTC on Sunday is 09:30 in Dubai: open. 05:30 UTC in London (BST) is 06:30: closed.
    assert office_status(WEEKDAYS_9_TO_6, "Asia/Dubai", at("2026-10-25T05:30")).open is True
    assert office_status(WEEKDAYS_9_TO_6, "Europe/London", at("2026-10-25T05:30")).open is False


def test_closing_time_itself_is_closed():
    assert office_status(WEEKDAYS_9_TO_6, "UTC", at("2026-10-26T17:59")).open is True  # Monday
    assert office_status(WEEKDAYS_9_TO_6, "UTC", at("2026-10-26T18:00")).open is False


def test_on_a_closed_day_it_says_when_the_office_reopens():
    status = office_status(WEEKDAYS_9_TO_6, "Asia/Dubai", at("2026-10-23T12:00"))  # Friday 16:00 in Dubai
    assert status.open is False
    assert status.reopens == "Sunday at 09:00"


def test_after_closing_it_reopens_the_next_working_morning():
    status = office_status(WEEKDAYS_9_TO_6, "UTC", at("2026-10-26T20:00"))  # Monday evening
    assert status.reopens == "tomorrow at 09:00"


def test_a_split_day_with_a_lunch_break():
    hours = {"mon": [["09:00", "13:00"], ["14:00", "18:00"]]}
    assert office_status(hours, "UTC", at("2026-10-26T13:30")).open is False
    assert office_status(hours, "UTC", at("2026-10-26T13:30")).reopens == "today at 14:00"
    assert office_status(hours, "UTC", at("2026-10-26T14:00")).open is True


def test_the_ai_always_gets_the_local_time_and_the_closed_message_when_closed():
    open_note = office_note(WEEKDAYS_9_TO_6, "Asia/Dubai", at("2026-10-25T05:30"))
    assert "Sunday 25 October 2026, 09:30" in open_note and "closed" not in open_note
    closed_note = office_note(WEEKDAYS_9_TO_6, "Asia/Dubai", at("2026-10-23T12:00"))
    assert "closed" in closed_note and "Sunday at 09:00" in closed_note


def test_an_unknown_time_zone_falls_back_to_utc_instead_of_failing_the_call():
    assert office_status(WEEKDAYS_9_TO_6, "Mars/Olympus", at("2026-10-26T10:00")).open is True


def test_a_week_away_says_next_so_it_cannot_be_heard_as_today():
    mondays = {"mon": [["09:00", "18:00"]]}
    status = office_status(mondays, "UTC", at("2026-10-26T20:00"))  # Monday evening, closed until next week
    assert status.reopens == "next Monday at 09:00"
    assert office_status(mondays, "UTC", at("2026-10-27T20:00")).reopens == "Monday at 09:00"  # from Tuesday
