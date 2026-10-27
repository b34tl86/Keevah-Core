"""Outage alerts to the super admins, and the incident history (System page → Alerts).

The engine is driven with a fake clock and a fake sender: no SMTP, no network. Monitors read fake checks, and the
line monitor talks to a fake local Asterisk manager on loopback, never to the organisation's PBX.
"""
import asyncio
import logging
from datetime import UTC, datetime, time, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from backend.models import AuditEvent, Incident, UserRole
from backend.services import alerts
from backend.services.alerts import monitors
from backend.services.alerts.engine import AlertEngine, Observation
from backend.services.notifications import Recipient
from tests.conftest import make_call_log, make_tenant, make_user
from tests.test_ami_service import ListingAmi

H = {"X-CSRF-Token": "test-csrf-token"}
START = datetime(2026, 10, 26, 9, 0, 0)  # naive UTC, like every stored time


class Clock:
    def __init__(self, start: datetime = START):
        self.t = start

    def __call__(self) -> datetime:
        return self.t

    def advance(self, **kw) -> None:
        self.t += timedelta(**kw)


class Outbox:
    """Stands in for notify_operators: keeps every notice, and reports one super admin reached (or not)."""

    def __init__(self):
        self.notices = []
        self.deliver = True

    def __call__(self, db, notice):
        self.notices.append(notice)
        return [(Recipient("Root", "root@example.com"), self.deliver, "sent" if self.deliver else "refused")]

    @property
    def subjects(self) -> list[str]:
        return [n.subject for n in self.notices]


def down(key="telephony", tenant_id=None, title="Telephony service isn't answering", detail="Not reachable"):
    return Observation(key, tenant_id, False, title, detail)


def up(key="telephony", tenant_id=None, title="Telephony service isn't answering", detail="Answering"):
    return Observation(key, tenant_id, True, title, detail)


@pytest.fixture
def factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def outbox():
    return Outbox()


@pytest.fixture
def awake(factory, clock, outbox):
    """An engine past its quiet first two minutes."""
    eng = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)
    clock.advance(minutes=3)
    return eng


def incidents(factory) -> list[Incident]:
    with factory() as db:
        return list(db.scalars(select(Incident).order_by(Incident.id)))


# ------------------------------------------------------------------ storm control


def test_alert_needs_two_failures(awake, outbox, factory):
    awake.observe([down()])
    assert outbox.notices == [] and incidents(factory) == []

    awake.observe([down()])
    [notice] = outbox.notices
    assert notice.severity == "critical"
    assert notice.subject == "Keevah: Critical · Telephony service isn't answering"
    assert any(line.startswith("Down · Telephony service isn't answering") for line in notice.lines)
    [incident] = incidents(factory)
    assert incident.closed_at is None and incident.down_sent is True
    assert incident.key == "telephony" and incident.tenant_id is None and incident.detail == "Not reachable"


def test_recovery_after_two_ok(awake, outbox, factory, clock):
    awake.observe([down()])
    awake.observe([down()])
    outbox.notices.clear()

    clock.advance(minutes=1)
    awake.observe([up()])
    assert outbox.notices == [] and incidents(factory)[0].closed_at is None

    clock.advance(minutes=1)
    awake.observe([up()])
    assert incidents(factory)[0].closed_at is not None
    assert outbox.notices == []  # closed; "Resolved" waits until it has stayed good for 15 minutes

    clock.advance(minutes=14)
    awake.observe([up()])
    assert outbox.notices == []  # 14 minutes good since the result that closed it
    clock.advance(minutes=1)
    awake.observe([up()])
    [notice] = outbox.notices
    assert notice.subject == "Keevah: Resolved · Telephony service isn't answering"
    assert notice.severity == "info"
    [incident] = incidents(factory)
    assert incident.closed_at is not None and incident.recovered_sent is True


def test_no_repeat_while_down(awake, outbox, factory, clock):
    for _ in range(10):
        awake.observe([down()])
        clock.advance(minutes=1)
    assert len(outbox.notices) == 1
    assert len(incidents(factory)) == 1


def test_transitions_in_one_round_one_email(awake, outbox, factory, clock):
    line = {"key": "line:7", "tenant_id": None, "title": "Phone line down for Globex"}
    for _ in range(2):
        awake.observe([down(), down("asterisk", title="Asterisk isn't answering"), down(**line)])
    [notice] = outbox.notices
    assert notice.subject == "Keevah: Critical · 3 down"
    assert sum(line.startswith("Down · ") for line in notice.lines) == 3

    # One recovering (good for the last 15 minutes) and one breaking in the same rounds: still one email for the
    # round that changes both.
    outbox.notices.clear()
    awake.observe([up()])
    awake.observe([up()])  # closed
    clock.advance(minutes=14)
    awake.observe([up(), down("gemini", title="Gemini can't be reached")])
    assert outbox.notices == []
    clock.advance(minutes=1)
    awake.observe([up(), down("gemini", title="Gemini can't be reached")])
    [notice] = outbox.notices
    assert notice.subject == "Keevah: Critical · 1 down, 1 resolved"
    assert any(line.startswith("Down · Gemini can't be reached") for line in notice.lines)
    assert any(line.startswith("Resolved · Telephony service isn't answering") for line in notice.lines)


def test_hourly_cap_12(awake, outbox, factory, clock):
    # 15 different problems, each opening in its own pair of rounds, all within half an hour.
    for n in range(15):
        for _ in range(2):
            awake.observe([down(f"check-{n}", title=f"Check {n} failed")])
            clock.advance(minutes=1)
    assert len(outbox.notices) == 12
    held = [i for i in incidents(factory) if not i.down_sent]
    assert [i.key for i in held] == ["check-12", "check-13", "check-14"]

    # An hour after the first email, the held ones go out together in one email.
    clock.advance(minutes=31)
    awake.observe([])
    assert len(outbox.notices) == 13
    assert outbox.notices[-1].subject == "Keevah: Critical · 3 down"
    assert all(i.down_sent for i in incidents(factory))


def test_quiet_first_two_minutes_then_sent(factory, clock, outbox):
    eng = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)
    eng.observe([down()])
    clock.advance(seconds=60)
    eng.observe([down()])
    clock.advance(seconds=50)  # 110 s after start
    eng.observe([down()])
    assert outbox.notices == []
    [incident] = incidents(factory)
    assert incident.closed_at is None and incident.down_sent is False  # recorded, not yet sent

    clock.advance(seconds=15)  # 125 s
    eng.observe([down()])
    [notice] = outbox.notices
    assert notice.subject == "Keevah: Critical · Telephony service isn't answering"
    assert incidents(factory)[0].down_sent is True


def test_flapping_check_sends_one_down_one_recovered(awake, outbox, factory, clock):
    # Down, up for one check, down, up, down ... then steady, then wobbling again without two failures in a row,
    # then steady for the 15 minutes a "Resolved" waits for (from the second good result in a row).
    pattern = "FF" "OF" "OF" "OF" "F" "OO" "FO" "FO" "FO" + "O" * 16
    for result in pattern:
        awake.observe([up() if result == "O" else down()])
        clock.advance(minutes=1)
    kinds = [n.subject.split(" · ")[0] for n in outbox.notices]
    assert kinds == ["Keevah: Critical", "Keevah: Resolved"]
    [incident] = incidents(factory)
    assert incident.closed_at is not None


def five_minute_checks(engine, clock, results: str) -> None:
    """One check every 5 minutes: F failed, O good."""
    for result in results:
        engine.observe([up() if result == "O" else down()])
        clock.advance(minutes=5)


def test_flapping_check_over_three_hours_sends_at_most_two_emails(awake, outbox, factory, clock):
    # Down 10 minutes, up 10 minutes, on a 5-minute check, for three hours; then it stays up.
    five_minute_checks(awake, clock, "FFOO" * 9)
    assert outbox.subjects == ["Keevah: Critical · Telephony service isn't answering"]
    five_minute_checks(awake, clock, "OOOO")
    assert outbox.subjects == ["Keevah: Critical · Telephony service isn't answering",
                               "Keevah: Resolved · Telephony service isn't answering"]
    # One incident, opened again each time it fell over within the hour, from the first failure to the last recovery.
    [incident] = incidents(factory)
    assert "It was down from 26 Oct 09:03 to 26 Oct 11:53 UTC" in outbox.notices[-1].lines[0]
    assert incident.recovered_sent is True


def test_reopen_within_hour_sends_nothing(awake, outbox, factory, clock):
    five_minute_checks(awake, clock, "FFOO")  # down at 09:03 (emailed), good again from 09:13
    five_minute_checks(awake, clock, "FF")  # fails again 10 minutes later, before its "Resolved" went out
    [incident] = incidents(factory)
    assert incident.closed_at is None and incident.down_sent is True and incident.recovered_sent is False
    assert len(outbox.notices) == 1  # no second "Down", and no "Resolved" for the 10 minutes it was up

    # Then it stays up: the one incident's one "Resolved".
    five_minute_checks(awake, clock, "OOOOO")
    assert outbox.subjects == ["Keevah: Critical · Telephony service isn't answering",
                               "Keevah: Resolved · Telephony service isn't answering"]
    assert len(incidents(factory)) == 1


def test_failing_again_after_its_resolved_went_out_is_a_new_incident(awake, outbox, factory, clock):
    awake.observe([down()])
    awake.observe([down()])  # 09:03
    clock.advance(minutes=5)
    five_minute_checks(awake, clock, "OOOOO")  # good from 09:08, closed by 09:13's result; "Resolved" at 09:28
    assert outbox.subjects[-1] == "Keevah: Resolved · Telephony service isn't answering"
    clock.t = datetime(2026, 10, 26, 9, 48)  # 20 minutes after the "Resolved", within the hour of recovering
    awake.observe([down()])
    clock.advance(minutes=5)
    awake.observe([down()])
    first, second = incidents(factory)
    assert first.closed_at == datetime(2026, 10, 26, 9, 8) and first.recovered_sent is True  # left as it was
    assert second.closed_at is None and second.opened_at == datetime(2026, 10, 26, 9, 48)
    assert outbox.subjects == ["Keevah: Critical · Telephony service isn't answering",
                               "Keevah: Resolved · Telephony service isn't answering",
                               "Keevah: Critical · Telephony service isn't answering"]


def test_recovered_sent_after_stable_15_minutes(awake, outbox, factory, clock):
    awake.observe([down()])
    awake.observe([down()])  # 09:03
    clock.advance(minutes=5)
    # Good at 09:08 (it came back then), 09:13 (the result that closes it: the hold counts from here), 09:18, 09:23.
    five_minute_checks(awake, clock, "OOOO")
    [incident] = incidents(factory)
    assert incident.closed_at == datetime(2026, 10, 26, 9, 8) and incident.recovered_sent is False
    assert len(outbox.notices) == 1  # 10 good minutes since it closed: not yet

    five_minute_checks(awake, clock, "O")  # 09:28: good for 15 minutes since it closed
    assert outbox.subjects[-1] == "Keevah: Resolved · Telephony service isn't answering"
    assert outbox.notices[-1].lines == [
        "Resolved · Telephony service isn't answering. It was down from 26 Oct 09:03 to 26 Oct 09:08 UTC (5 min)."]
    five_minute_checks(awake, clock, "OOOO")
    awake.remind()
    assert len(outbox.notices) == 2  # once


def test_new_incident_after_an_hour_sends_down_again(awake, outbox, factory, clock):
    awake.observe([down()])
    awake.observe([down()])  # 09:03
    clock.advance(minutes=5)
    five_minute_checks(awake, clock, "OOOOO")  # good from 09:08; "Resolved" at 09:28
    clock.t = datetime(2026, 10, 26, 10, 8)  # an hour after it came back
    awake.observe([down()])
    clock.advance(minutes=5)
    awake.observe([down()])
    first, second = incidents(factory)
    assert first.closed_at == datetime(2026, 10, 26, 9, 8)  # left as it was
    assert second.closed_at is None and second.opened_at == datetime(2026, 10, 26, 10, 8)
    assert outbox.subjects == ["Keevah: Critical · Telephony service isn't answering",
                               "Keevah: Resolved · Telephony service isn't answering",
                               "Keevah: Critical · Telephony service isn't answering"]


def test_reopen_survives_restart(factory, clock, outbox):
    first = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)
    clock.advance(minutes=3)
    five_minute_checks(first, clock, "FFOO")  # down at 09:03 (emailed), closed as of 09:13
    # A restart, then the check fails again within the hour: the incident in the database opens again.
    second = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)
    five_minute_checks(second, clock, "FF")
    [incident] = incidents(factory)
    assert incident.closed_at is None and incident.opened_at == datetime(2026, 10, 26, 9, 3)
    assert len(outbox.notices) == 1

    # The recovery's hold survives a restart too: one "Resolved", once it has been good for 15 minutes since the
    # result that closed it (09:38), as the check's results after the restart show.
    five_minute_checks(second, clock, "OO")  # good at 09:33 and 09:38 (closed)
    third = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)
    clock.advance(minutes=3)
    third.observe([])  # 09:46
    assert len(outbox.notices) == 1
    clock.advance(minutes=2)
    third.observe([up()])  # 09:48: 10 good minutes
    assert len(outbox.notices) == 1
    clock.advance(minutes=5)
    third.observe([up()])  # 09:53: 15
    assert outbox.subjects[-1] == "Keevah: Resolved · Telephony service isn't answering"
    fourth = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)
    clock.advance(minutes=3)
    fourth.observe([up()])
    assert len(outbox.notices) == 2


def test_a_failure_before_a_restart_still_holds_the_resolved(factory, clock, outbox):
    first = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)
    clock.advance(minutes=3)
    five_minute_checks(first, clock, "FFOOF")  # down 09:03; closed by 09:18's result; failed again at 09:23
    second = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)  # 09:28
    clock.t = datetime(2026, 10, 26, 9, 40)
    second.observe([])  # 27 minutes after it came back, but its latest result was a failure
    clock.t = datetime(2026, 10, 26, 10, 0)
    second.observe([])
    assert len(outbox.notices) == 1
    five_minute_checks(second, clock, "OOOO")  # good again at 10:00 and 10:05 (the hold starts again), ... 10:15
    assert len(outbox.notices) == 1
    five_minute_checks(second, clock, "O")  # 10:20
    assert outbox.subjects[-1] == "Keevah: Resolved · Telephony service isn't answering"


def test_a_failure_inside_the_hold_starts_it_again(awake, outbox, factory, clock):
    awake.observe([down()])
    awake.observe([down()])  # 09:03
    clock.advance(minutes=5)
    five_minute_checks(awake, clock, "OOO")  # good at 09:08, 09:13 (closes it: the hold starts), 09:18
    five_minute_checks(awake, clock, "F")  # 09:23: one failure, not enough to open it again
    five_minute_checks(awake, clock, "OOOO")  # 09:28, 09:33 (good again: the hold starts again), 09:38, 09:43
    assert len(outbox.notices) == 1  # well past 15 minutes since it closed, but not 15 good minutes in a row
    five_minute_checks(awake, clock, "O")  # 09:48: 15 good minutes since 09:33
    assert outbox.subjects[-1] == "Keevah: Resolved · Telephony service isn't answering"
    assert "It was down from 26 Oct 09:03 to 26 Oct 09:08 UTC" in outbox.notices[-1].lines[0]
    assert len(incidents(factory)) == 1


def test_a_held_resolved_is_settled_when_the_check_stops_being_watched(awake, outbox, factory, clock):
    awake.observe([down()])
    awake.observe([down()])  # 09:03
    clock.advance(minutes=5)
    five_minute_checks(awake, clock, "OO")  # closed; its "Resolved" waits
    assert awake.open_keys() == {("telephony", None)}  # still followed, for its "Resolved"
    awake.forget("telephony", None, "not set up any more")
    awake.observe([])
    assert outbox.subjects[-1] == "Keevah: No longer watched · Telephony service isn't answering"
    assert awake.open_keys() == set()
    clock.advance(hours=1)
    awake.observe([])
    assert len(outbox.notices) == 2


LINE = {"key": "line:7", "tenant_id": None, "title": "Phone line down for Globex"}


def flap_with_other_checks(engine, clock, pattern: str, line_after: float, others_after: list[float],
                           drift_ms: float = 0.0) -> None:
    """The line check every 5 minutes (pattern: F failed, O good) and other checks every minute, all on the
    scheduler's one lattice: each report comes some seconds after its tick, and each tick runs drift_ms later than
    the one before (the scheduler loop's own lateness), wrapping at its 5-second step."""
    start = clock()
    for k, result in enumerate(pattern):
        events = []
        for m in range(5):
            n = k * 5 + m  # minutes since the scheduler started
            tick = start + timedelta(minutes=n, seconds=(n * 12 * drift_ms / 1000) % 5)
            events += [(tick + timedelta(seconds=after), [up(f"other-{i}", title=f"Other {i}")])
                       for i, after in enumerate(others_after)]
            if m == 0:
                events.append((tick + timedelta(seconds=line_after), [up(**LINE) if result == "O" else down(**LINE)]))
        for at, observations in sorted(events, key=lambda e: e[0]):
            clock.t = at
            engine.observe(observations)


@pytest.mark.parametrize("pattern", ["FFOO", "FFOOOO"])
@pytest.mark.parametrize(("line_after", "others_after"), [(0.0, [0.0]), (0.3, [0.1]), (0.05, [0.1])],
                         ids=["same-instant", "line-later", "line-sooner"])
def test_another_check_reporting_in_the_same_tick_never_releases_resolved(awake, outbox, clock, pattern,
                                                                          line_after, others_after):
    # 3 hours of flapping, then it stays up. The other checks report in the same scheduler tick as the line, at the
    # same instant or just before or after it, including the tick where the line fails again.
    flap_with_other_checks(awake, clock, pattern * (36 // len(pattern)) + "OOOO", line_after, others_after)
    assert outbox.subjects == ["Keevah: Critical · Phone line down for Globex",
                               "Keevah: Resolved · Phone line down for Globex"]


@pytest.mark.parametrize("drift_ms", [0.0, 1.0, 3.0])
def test_flapping_with_scheduler_drift_sends_at_most_two_emails(awake, outbox, clock, drift_ms):
    # Telephony and Asterisk every minute, the line every 5 minutes, each a little after its tick, as measured.
    flap_with_other_checks(awake, clock, "FFOO" * 9 + "OOOO", 0.08, [0.02, 0.04], drift_ms)
    assert outbox.subjects == ["Keevah: Critical · Phone line down for Globex",
                               "Keevah: Resolved · Phone line down for Globex"]


def test_open_incidents_survive_restart(factory, clock, outbox):
    first = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)
    clock.advance(minutes=3)
    first.observe([down()])
    first.observe([down()])
    assert len(outbox.notices) == 1

    # The server restarts mid-outage: the same problem is still there, and no second "down" goes out.
    clock.advance(minutes=1)
    second = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)
    for _ in range(5):
        clock.advance(minutes=1)
        second.observe([down()])
    assert len(outbox.notices) == 1 and len(incidents(factory)) == 1

    second.observe([up()])
    second.observe([up()])
    clock.advance(minutes=15)
    second.observe([up()])
    assert [n.subject for n in outbox.notices][1] == "Keevah: Resolved · Telephony service isn't answering"
    assert len(outbox.notices) == 2

    # A "down" still held by the quiet period when the server stopped goes out after the next start.
    third = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)
    third.observe([down("asterisk", title="Asterisk isn't answering")])
    third.observe([down("asterisk", title="Asterisk isn't answering")])
    clock.advance(minutes=1)
    fourth = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)
    fourth.observe([])
    assert len(outbox.notices) == 2  # quiet after this start too
    clock.advance(minutes=3)
    fourth.observe([])
    assert outbox.notices[-1].subject == "Keevah: Critical · Asterisk isn't answering"


def test_email_outage_reported_on_recovery(awake, outbox, factory, clock):
    mail = {"key": "email", "title": "Email server isn't working"}
    awake.observe([down(**mail, detail="Couldn't connect to smtp.test:587")])
    clock.advance(minutes=15)
    awake.observe([down(**mail, detail="Couldn't connect to smtp.test:587")])  # opens at 09:03
    # Something else breaks meanwhile: it can't be emailed either, and nothing is tried.
    awake.observe([down()])
    awake.observe([down()])
    assert outbox.notices == []
    assert {i.key for i in incidents(factory) if i.closed_at is None} == {"email", "telephony"}

    clock.advance(minutes=15)
    awake.observe([up(**mail)])  # 09:33
    clock.advance(minutes=15)
    awake.observe([up(**mail)])  # 09:48: email works again, so what was held goes out at once
    [notice] = outbox.notices
    assert notice.lines[0].startswith("Down · Telephony service isn't answering")
    clock.advance(minutes=15)
    awake.observe([up(**mail)])  # 10:03: and the email server's own "Resolved" after its 15 good minutes
    text = "\n".join(outbox.notices[-1].lines)
    assert "Resolved · Email server isn't working" in text
    assert "down from 26 Oct 09:03 to 26 Oct 09:33 UTC (30 min)" in text
    assert "alerts couldn't be emailed" in text
    assert all(i.down_sent for i in incidents(factory))


def test_undelivered_alert_is_retried(awake, outbox, factory, clock):
    outbox.deliver = False
    awake.observe([down()])
    awake.observe([down()])
    assert len(outbox.notices) == 1 and incidents(factory)[0].down_sent is False
    awake.observe([down()])
    assert len(outbox.notices) == 1  # not retried every round
    outbox.deliver = True
    clock.advance(minutes=6)
    awake.observe([down()])
    assert len(outbox.notices) == 2 and incidents(factory)[0].down_sent is True


def test_daily_reminder_while_open(awake, outbox, factory, clock):
    awake.remind()
    assert outbox.notices == []  # nothing open, nothing to say

    awake.observe([down()])
    awake.observe([down()])
    awake.remind()
    assert len(outbox.notices) == 1  # opened at 09:03, after this morning's 09:00: nothing to remind yet
    clock.advance(hours=23, minutes=57)  # 09:00 the next day, when the scheduler runs it
    awake.remind()
    assert len(outbox.notices) == 2
    reminder = outbox.notices[-1]
    assert reminder.subject == "Keevah: Critical · Still down · Telephony service isn't answering"
    assert any(line.startswith("Still down · Telephony service isn't answering, since 26 Oct 09:03 UTC")
               for line in reminder.lines)
    assert incidents(factory)[0].last_reminded_at == clock()

    awake.observe([up()])
    awake.observe([up()])
    clock.advance(days=1)
    awake.observe([up()])  # still good: its "Resolved" goes
    awake.remind()
    assert len(outbox.notices) == 3  # the "resolved" email only; no reminder once nothing is open


def test_held_reminder_survives_a_restart(factory, clock, outbox):
    first = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)
    clock.advance(minutes=3)
    first.observe([down()])
    first.observe([down()])  # opened 09:03, "down" sent
    clock.t = datetime(2026, 10, 27, 8, 59, 30)
    second = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)  # a restart just before 09:00
    clock.t = datetime(2026, 10, 27, 9, 0)
    second.remind()  # due, but in the quiet minutes after start: held
    assert len(outbox.notices) == 1
    clock.t = datetime(2026, 10, 27, 9, 1)
    third = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)  # and another restart
    clock.advance(minutes=3)
    third.observe([])
    assert outbox.notices[-1].subject == "Keevah: Critical · Still down · Telephony service isn't answering"
    third.observe([])
    assert len(outbox.notices) == 2  # once a day


def test_no_reminder_right_after_a_down(factory, clock, outbox):
    clock.t = datetime(2026, 10, 26, 8, 50)
    eng = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)
    clock.t = datetime(2026, 10, 26, 8, 57)
    eng.observe([down()])
    clock.t = datetime(2026, 10, 26, 8, 58)
    eng.observe([down()])  # "Down" at 08:58
    clock.t = datetime(2026, 10, 26, 9, 0)
    eng.remind()
    assert len(outbox.notices) == 1  # no "Still down" two minutes after the "Down"
    clock.t = datetime(2026, 10, 26, 21, 30)
    asterisk = {"key": "asterisk", "title": "Asterisk isn't answering"}
    eng.observe([down(**asterisk)])
    eng.observe([down(**asterisk)])  # "Down" at 21:30; and no reminder in the evening for the 08:58 one
    assert outbox.subjects == ["Keevah: Critical · Telephony service isn't answering",
                               "Keevah: Critical · Asterisk isn't answering"]

    clock.t = datetime(2026, 10, 27, 9, 0)
    eng.remind()  # the 08:58 one was told 24 hours ago; the 21:30 one only 11 and a half
    assert outbox.subjects[-1] == "Keevah: Critical · Still down · Telephony service isn't answering"
    clock.t = datetime(2026, 10, 28, 9, 0)
    eng.remind()
    assert outbox.subjects[-1] == "Keevah: Critical · 2 still down"
    assert len(outbox.notices) == 4


def test_notice_sent_but_not_recorded_is_logged_and_sent_again(engine, clock, caplog):
    from sqlalchemy.exc import OperationalError
    from sqlalchemy.orm import Session

    class FlakySession(Session):
        fail_next_commit = False

        def commit(self):
            if FlakySession.fail_next_commit:
                FlakySession.fail_next_commit = False
                raise OperationalError("COMMIT", {}, Exception("database is locked"))
            super().commit()

    factory = sessionmaker(bind=engine, class_=FlakySession, autoflush=False, expire_on_commit=False)
    outbox = Outbox()

    def notify(db, notice):
        if not outbox.notices:  # the first send goes out, then saving "sent" fails
            FlakySession.fail_next_commit = True
        return outbox(db, notice)

    eng = AlertEngine(factory, notify=notify, now=clock, tz=UTC)
    clock.advance(minutes=3)
    eng.observe([down()])
    with caplog.at_level(logging.ERROR):
        eng.observe([down()])  # must not raise
    assert len(outbox.notices) == 1
    assert "may go out again" in caplog.text
    assert incidents(factory)[0].down_sent is False
    eng.observe([down()])  # at least once: it goes out again, and this time it's recorded
    assert outbox.subjects == ["Keevah: Critical · Telephony service isn't answering"] * 2
    assert incidents(factory)[0].down_sent is True


def test_forgetting_an_emailed_incident_says_so_in_the_next_notice(awake, outbox, factory, clock):
    awake.observe([down()])
    awake.observe([down()])
    awake.forget("telephony", None, "not set up any more")
    awake.observe([])
    assert len(outbox.notices) == 2
    notice = outbox.notices[-1]
    assert notice.subject == "Keevah: No longer watched · Telephony service isn't answering"
    assert notice.lines == ["No longer watched · Telephony service isn't answering: not set up any more."]
    assert notice.severity == "info"
    [incident] = incidents(factory)
    assert incident.closed_at is not None and incident.recovered_sent is True

    # One whose "down" never went out is closed without a word.
    quiet = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)
    quiet.observe([down("asterisk", title="Asterisk isn't answering")])
    quiet.observe([down("asterisk", title="Asterisk isn't answering")])
    quiet.forget("asterisk", None, "not set up any more")
    clock.advance(minutes=3)
    quiet.observe([])
    assert len(outbox.notices) == 2


def test_report_is_a_no_op_until_an_engine_runs(factory, clock, outbox):
    alerts.report(down("backup", title="Backup failed"))  # before start: nothing, and no error
    eng = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)
    clock.advance(minutes=3)
    alerts.install(eng)
    try:
        alerts.report(down("backup", title="Backup failed"))
        alerts.report(down("backup", title="Backup failed"))
    finally:
        alerts.install(None)
    assert outbox.subjects == ["Keevah: Critical · Backup failed"]


# ------------------------------------------------------------------ monitors


async def test_gemini_monitor_counts_calls_that_could_not_reach_gemini(factory, db, tenant):
    async def gemini_fine(_models):
        return []

    now = datetime(2026, 10, 26, 9, 0)
    for minutes in (2, 5, 30):
        make_call_log(db, tenant, started_at=now - timedelta(minutes=minutes), end_reason="connect_failed")
    make_call_log(db, tenant, started_at=now - timedelta(minutes=1), end_reason="caller_hangup")
    obs = await monitors.gemini_observation(factory, check=gemini_fine, now=lambda: now)
    assert obs.ok is True  # two in the last 10 minutes

    make_call_log(db, tenant, started_at=now - timedelta(minutes=9), end_reason="connect_failed")
    obs = await monitors.gemini_observation(factory, check=gemini_fine, now=lambda: now)
    assert obs.ok is False and obs.key == "gemini"
    assert obs.detail == "3 calls in the last 10 minutes couldn't connect to Gemini"


async def test_gemini_monitor_leaves_out_test_calls(factory, db, tenant):
    async def gemini_fine(_models):
        return []

    now = datetime(2026, 10, 26, 9, 0)
    for minutes, is_test in ((2, False), (5, False), (8, True)):
        make_call_log(db, tenant, started_at=now - timedelta(minutes=minutes), end_reason="connect_failed",
                      is_test=is_test)
    obs = await monitors.gemini_observation(factory, check=gemini_fine, now=lambda: now)
    assert obs.ok is True  # two real calls; the test call doesn't count, as on the System page


async def test_gemini_monitor_watches_nothing_without_a_key(factory, monkeypatch):
    from backend.config import settings

    async def must_not_check(_models):
        raise AssertionError("checked Gemini without a key")

    monkeypatch.setattr(settings, "gemini_api_key", "  ")
    assert await monitors.gemini_observation(factory, check=must_not_check) is None  # not set up: nothing to watch


def test_email_monitor_logs_in_and_sends_nothing(monkeypatch):
    from backend.services import email_service

    seen = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            seen.append(("connect", host, port))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            seen.append(("quit",))

        def starttls(self, context):
            seen.append(("starttls",))

        def login(self, username, password):
            seen.append(("login", username))

        def send_message(self, *a, **kw):
            raise AssertionError("the email check must not send anything")

        sendmail = send_message

    monkeypatch.setattr(monitors.smtplib, "SMTP", FakeSMTP)
    config = email_service.SmtpConfig("smtp.test", 587, "keevah", "pw", "from@test", True)
    assert monitors.smtp_login(config) == (True, "Signed in to smtp.test:587")
    assert seen == [("connect", "smtp.test", 587), ("starttls",), ("login", "keevah"), ("quit",)]


@pytest.fixture
async def local_manager(monkeypatch):
    """Keevah's own Asterisk manager (fake): Acme's trunk registers; Globex's and Initech's have no registration
    and are judged by their contact; Hooli's trunk doesn't exist."""
    from backend.config import settings

    contacts = {"globex-trunk": "Unreachable", "initech-trunk": "Unknown", "acme-trunk": "Reachable"}

    def endpoint(msg):
        trunk = msg.get("Endpoint")
        if trunk not in contacts:
            return f"Unable to retrieve endpoint {trunk}"
        return [{"Event": "EndpointDetail", "ObjectName": trunk},
                {"Event": "ContactStatusDetail", "AOR": trunk, "Status": contacts[trunk]}]

    server = ListingAmi({
        "PJSIPShowRegistrationsOutbound": [
            {"Event": "OutboundRegistrationDetail", "ObjectName": "acme-reg", "Endpoint": "acme-trunk",
             "Status": "Registered"},
            # Asterisk lists each registration's outbound auth after it (FreePBX names it like the trunk).
            {"Event": "AuthDetail", "ObjectName": "acme-trunk", "Username": "acme", "Password": "fake-auth-pw"},
        ],
        "PJSIPShowEndpoint": endpoint,
    })
    await server.start()
    monkeypatch.setattr(settings, "asterisk_ami_host", "127.0.0.1")
    monkeypatch.setattr(settings, "asterisk_ami_port", server.port)
    monkeypatch.setattr(settings, "asterisk_ami_username", "keevah")
    monkeypatch.setattr(settings, "asterisk_ami_secret", "local-secret")
    yield server
    await server.stop()


class CustomerPbx:
    """An organisation's own PBX manager. The line monitor must never connect to it."""

    def __init__(self):
        self.connections = 0

    async def start(self) -> int:
        async def handle(reader, writer):
            self.connections += 1
            writer.close()

        self.server = await asyncio.start_server(handle, "127.0.0.1", 0)
        return self.server.sockets[0].getsockname()[1]

    async def stop(self):
        self.server.close()
        await self.server.wait_closed()


def wire(db, tenant, trunk):
    """Both wiring fields, as a super admin enters them: the trunk, and the route it sends calls to."""
    tenant.asterisk_trunk, tenant.asterisk_context = trunk, f"from-{trunk}"
    db.commit()


def test_line_watched_only_once_both_wiring_fields_are_set(db):
    trunk_only = make_tenant(db, "Trunk only", "trunkonly")
    trunk_only.asterisk_trunk = "trunkonly-pbx"
    route_only = make_tenant(db, "Route only", "routeonly")
    route_only.asterisk_context = "from-routeonly"
    blank = make_tenant(db, "Blank", "blank")
    blank.asterisk_trunk, blank.asterisk_context = "acme-pbx-2", "  "
    db.commit()
    assert monitors.watched_lines(db) == []

    wired = make_tenant(db, "Wired", "wired")
    wire(db, wired, "wired-pbx")
    off = make_tenant(db, "Off", "off")
    wire(db, off, "off-pbx")
    off.is_active = False
    db.commit()
    assert monitors.watched_lines(db) == [monitors.Line(wired.id, "Wired", "wired-pbx")]


async def test_line_monitor_reads_local_trunk_status_never_customer_pbx(db, local_manager, monkeypatch):
    from backend.services import ami_service

    customer = CustomerPbx()
    pbx_port = await customer.start()

    async def no_customer_login(*_a, **_kw):
        raise AssertionError("the line monitor must never log in to a customer PBX")

    monkeypatch.setattr(ami_service, "check_ami", no_customer_login)

    orgs = {}
    for name, sub, trunk in (("Acme", "acme", "acme-trunk"), ("Globex", "globex", "globex-trunk"),
                             ("Initech", "initech", "initech-trunk"), ("Hooli", "hooli", "hooli-trunk")):
        t = make_tenant(db, name, sub)
        t.pbx_host, t.pbx_port = "127.0.0.1", pbx_port
        wire(db, t, trunk)
        orgs[name] = t
    try:
        lines = monitors.watched_lines(db)
        observations = await monitors.line_observations(lines)
    finally:
        await customer.stop()

    by_org = {o.tenant_id: o for o in observations}
    assert by_org[orgs["Acme"].id].ok is True  # registered
    assert by_org[orgs["Globex"].id].ok is False  # no registration; its contact is unreachable
    assert by_org[orgs["Globex"].id].detail == "Trunk globex-trunk is Unreachable"
    assert by_org[orgs["Initech"].id].ok is True  # "Unknown" counts as ok
    assert by_org[orgs["Hooli"].id].ok is False
    assert by_org[orgs["Hooli"].id].detail == "Asterisk has no trunk called hooli-trunk."
    assert {o.key for o in observations} == {f"line:{t.id}" for t in orgs.values()}
    assert by_org[orgs["Globex"].id].title == "Phone line down for Globex"
    assert customer.connections == 0
    logins = [a for a in local_manager.actions if a["Action"] == "Login"]
    assert logins and all(a["Username"] == "keevah" for a in logins)


async def one_line(db, name, trunk):
    tenant = make_tenant(db, name, name.lower())
    wire(db, tenant, trunk)
    [observation] = await monitors.line_observations(monitors.watched_lines(db))
    return observation


async def test_line_registered_trunk_whose_auth_shares_its_name_reads_up(db, local_manager):
    obs = await one_line(db, "Acme", "acme-trunk")
    assert obs.ok is True and obs.detail == "Trunk acme-trunk is Registered"
    assert not any(a["Action"] == "PJSIPShowEndpoint" for a in local_manager.actions)  # its registration decides


async def test_line_auth_only_match_is_not_read_as_down(db, local_manager):
    # A registration with its own name and no endpoint= option, whose outbound auth is named like the trunk: the
    # auth says nothing about the line, so the trunk's contact decides.
    local_manager.lists["PJSIPShowRegistrationsOutbound"] += [
        {"Event": "OutboundRegistrationDetail", "ObjectName": "initech-reg", "Status": "Registered"},
        {"Event": "AuthDetail", "ObjectName": "initech-trunk", "Username": "initech", "Password": "fake-auth-pw"},
    ]
    obs = await one_line(db, "Initech", "initech-trunk")
    assert obs.ok is True and obs.detail == "Trunk initech-trunk is Unknown"


async def test_line_registration_without_status_is_judged_by_its_contact(db, local_manager):
    # A registration whose state Asterisk can't find (e.g. during a reload) can't tell either way.
    local_manager.lists["PJSIPShowRegistrationsOutbound"] += [
        {"Event": "OutboundRegistrationDetail", "ObjectName": "initech-trunk"}]
    obs = await one_line(db, "Initech", "initech-trunk")
    assert obs.ok is True and obs.detail == "Trunk initech-trunk is Unknown"


async def test_line_monitor_skips_unwired_and_inactive(db, factory, clock, outbox, local_manager):
    wired = make_tenant(db, "Acme", "acme")
    wire(db, wired, "acme-trunk")
    make_tenant(db, "Unwired", "unwired")  # no trunk yet: not watched
    gone = make_tenant(db, "Gone", "gone")
    wire(db, gone, "gone-trunk")
    gone.is_active = False
    db.commit()

    lines = monitors.watched_lines(db)
    assert [(line.tenant_id, line.trunk) for line in lines] == [(wired.id, "acme-trunk")]
    observations = await monitors.line_observations(lines)
    assert [o.tenant_id for o in observations] == [wired.id]

    # A line that stops being watched while down is closed, and the next notice says so (never "resolved", never
    # reminded about); a watched one stays as it is.
    eng = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)
    clock.advance(minutes=3)
    for _ in range(2):
        eng.observe([down(f"line:{gone.id}", gone.id, title="Phone line down for Gone"),
                     down(f"line:{wired.id}", wired.id, title="Phone line down for Acme")])
    outbox.notices.clear()
    # (The trunk is set on these objects only until Task 7 adds the column, so hand the round this session's view.)
    await monitors.lines_round(eng, factory, find_lines=lambda _db: lines)
    assert eng.open_keys("line:") == {(f"line:{wired.id}", wired.id)}
    [notice] = outbox.notices
    assert notice.subject == "Keevah: No longer watched · Phone line down for Gone"
    assert notice.lines == [("No longer watched · Phone line down for Gone: "
                             "the organisation was deactivated or its phone wiring removed.")]
    clock.t = datetime(2026, 10, 27, 9, 0)
    eng.remind()
    assert [n.subject for n in outbox.notices][1:] == ["Keevah: Critical · Still down · Phone line down for Acme"]


async def test_line_incidents_stop_being_watched_when_the_local_manager_is_not_set_up(db, factory, clock, outbox,
                                                                                  monkeypatch):
    from backend.config import settings

    acme = make_tenant(db, "Acme", "acme")
    wire(db, acme, "acme-trunk")
    eng = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)
    clock.advance(minutes=3)
    for _ in range(2):
        eng.observe([down(f"line:{acme.id}", acme.id, title="Phone line down for Acme")])
    outbox.notices.clear()
    lines = monitors.watched_lines(db)
    assert [line.tenant_id for line in lines] == [acme.id]
    monkeypatch.setattr(settings, "asterisk_ami_username", "")
    await monitors.lines_round(eng, factory, find_lines=lambda _db: lines)
    assert eng.open_keys() == set()
    assert [n.lines for n in outbox.notices] == [
        ["No longer watched · Phone line down for Acme: Keevah's Asterisk manager isn't set up."]]


async def test_line_monitor_reports_nothing_when_the_local_manager_is_down(db, monkeypatch):
    from backend.config import settings

    probe = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
    port = probe.sockets[0].getsockname()[1]
    probe.close()
    await probe.wait_closed()
    monkeypatch.setattr(settings, "asterisk_ami_host", "127.0.0.1")
    monkeypatch.setattr(settings, "asterisk_ami_port", port)
    monkeypatch.setattr(settings, "asterisk_ami_username", "keevah")
    acme = make_tenant(db, "Acme", "acme")
    wire(db, acme, "acme-trunk")
    lines = monitors.watched_lines(db)
    assert [line.tenant_id for line in lines] == [acme.id]
    # The Asterisk monitor reports the manager itself; every line going "down" with it would be noise.
    assert await monitors.line_observations(lines) == []


def test_lifespan_registers_the_monitors(engine, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import main
    from backend.services.scheduler import Scheduler

    sched = Scheduler(sessionmaker(bind=engine), lock_path=tmp_path / "s.lock")

    async def no_run() -> bool:  # registration only: no check may touch the network here
        return True

    monkeypatch.setattr(sched, "start", no_run)
    monkeypatch.setattr(main, "scheduler", sched)
    monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=engine))
    with TestClient(main.create_app()):
        assert alerts.current() is not None
    assert alerts.current() is None
    jobs = {j.name: j for j in sched.jobs}
    assert jobs["monitor_telephony"].every == timedelta(seconds=60)
    assert jobs["monitor_asterisk"].every == timedelta(seconds=60)
    assert jobs["monitor_gemini"].every == timedelta(minutes=5)
    assert jobs["monitor_lines"].every == timedelta(minutes=5)
    assert jobs["monitor_email"].every == timedelta(minutes=15)
    assert jobs["alert_reminder"].daily_at == time(9, 0)


# ------------------------------------------------------------------ routes and the System page


def test_incidents_route_super_admin_only(super_admin_client, admin_client, viewer_client, client, db, tenant):
    from backend.database import utcnow

    now = utcnow()
    db.add_all([
        Incident(key="telephony", title="Telephony service isn't answering", detail="Not reachable",
                 opened_at=now - timedelta(minutes=10), down_sent=True),
        Incident(key=f"line:{tenant.id}", tenant_id=tenant.id, title="Phone line down for Test Corp",
                 detail="Trunk t is Unreachable", opened_at=now - timedelta(days=3),
                 closed_at=now - timedelta(days=2), down_sent=True, recovered_sent=True),
        Incident(key="gemini", title="Gemini can't be reached", detail="x",
                 opened_at=now - timedelta(days=41), closed_at=now - timedelta(days=40)),
    ])
    db.commit()

    assert admin_client.get("/api/system/incidents").status_code == 403
    assert viewer_client.get("/api/system/incidents").status_code == 403
    assert client.get("/api/system/incidents").status_code == 401

    body = super_admin_client.get("/api/system/incidents").json()
    assert [i["key"] for i in body["open"]] == ["telephony"]
    assert [i["key"] for i in body["recent"]] == [f"line:{tenant.id}"]
    line = body["recent"][0]
    assert line["tenant_id"] == tenant.id and line["tenant_name"] == "Test Corp"
    assert set(line) == {"id", "key", "tenant_id", "tenant_name", "title", "detail", "opened_at", "closed_at"}
    assert body["open"][0]["tenant_name"] is None and body["open"][0]["closed_at"] is None

    longer = super_admin_client.get("/api/system/incidents?days=60").json()
    assert [i["key"] for i in longer["recent"]] == [f"line:{tenant.id}", "gemini"]
    assert super_admin_client.get("/api/system/incidents?days=0").status_code == 422


def test_test_alert_sent_and_audited(super_admin_client, admin_client, viewer_client, db, mail_server):
    make_user(db, "second@example.com", UserRole.super_admin)
    assert admin_client.post("/api/system/alerts/test", headers=H).status_code == 403
    assert viewer_client.post("/api/system/alerts/test", headers=H).status_code == 403

    response = super_admin_client.post("/api/system/alerts/test", headers=H)
    assert response.status_code == 202 and response.json() == {"sent": 2}
    assert sorted(m["to"] for m in mail_server) == ["root@example.com", "second@example.com"]
    assert all(m["subject"] == "Keevah: Test alert" for m in mail_server)
    [event] = db.scalars(select(AuditEvent).where(AuditEvent.action == "alert.test_sent")).all()
    assert event.actor_email == "root@example.com" and event.details == {"sent": 2, "recipients": 2}


def test_test_alert_without_email_server_sends_none(super_admin_client, db, no_mail_server):
    response = super_admin_client.post("/api/system/alerts/test", headers=H)
    assert response.status_code == 202 and response.json() == {"sent": 0}
    [event] = db.scalars(select(AuditEvent).where(AuditEvent.action == "alert.test_sent")).all()
    assert event.outcome == "failure"


def test_system_page_says_when_alerts_cannot_be_delivered(super_admin_client, no_mail_server):
    checks = super_admin_client.get("/api/system/status").json()["checks"]
    [row] = [c for c in checks if c["name"] == "alerts"]
    assert row["status"] == "warning" and row["detail"] == "Alerts can't be delivered: no email server"


def test_alerts_row_warns_without_an_active_super_admin(db, mail_server):
    from backend.services.system_status import check_alerts

    make_user(db, "off@example.com", UserRole.super_admin, is_active=False)
    row = check_alerts(db)
    assert row.status == "warning" and row.detail == "Alerts can't be delivered: no active super admin"


def test_system_page_alerts_row_ok_with_email_server(super_admin_client, mail_server):
    checks = super_admin_client.get("/api/system/status").json()["checks"]
    [row] = [c for c in checks if c["name"] == "alerts"]
    assert row["status"] == "ok" and row["detail"] == "Emailed to 1 super admin"


def test_steady_since_reaches_existing_databases(tmp_path):
    from sqlalchemy import create_engine, text

    from backend.database import run_migrations

    eng = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with eng.begin() as conn:
        conn.execute(text("CREATE TABLE tenants (id INTEGER PRIMARY KEY, name VARCHAR)"))
        conn.execute(text("CREATE TABLE incidents (id INTEGER PRIMARY KEY, key VARCHAR(64), closed_at DATETIME)"))
        conn.execute(text("INSERT INTO incidents (id, key) VALUES (1, 'telephony')"))
    run_migrations(eng)
    run_migrations(eng)  # twice is harmless
    with eng.begin() as conn:
        assert conn.execute(text("SELECT steady_since FROM incidents WHERE id = 1")).scalar() is None


async def test_line_registration_message_uses_the_possessive_rule(db, local_manager):
    local_manager.lists["PJSIPShowRegistrationsOutbound"] += [
        {"Event": "OutboundRegistrationDetail", "ObjectName": "lines-reg", "Endpoint": "acme-lines",
         "Status": "Rejected"}]
    obs = await one_line(db, "Acme", "acme-lines")
    assert obs.ok is False and obs.detail == "Trunk acme-lines' registration is Rejected"
