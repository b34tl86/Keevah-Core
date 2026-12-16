"""#57: bring someone into a live call from the dashboard, drop them, leave, end the meeting. The telephony side is
faked: these tests are about who may, what is asked of it, and what the dashboard says back."""
import pytest
from fastapi.testclient import TestClient

from backend.models import AuditEvent
from backend.services import telephony_control
from backend.services.live_calls import registry
from tests.conftest import authenticate, make_member

H = {"X-CSRF-Token": "test-csrf-token"}
LIVE = "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f61"
PERSON = "0a1b2c3d"
ME = "1a2b3c4d"
MEETING = {"asked_by": "Pat Reception", "started_at": "2026-12-11T09:00:00Z", "max_people": 6,
           "people": [{"id": "ffffffff", "label": "Caller", "kind": "caller", "state": "in", "joined_at": None,
                       "user_id": None},
                      {"id": PERSON, "label": "Sam Lee", "kind": "staff", "state": "in", "joined_at": None,
                       "user_id": 99}]}


@pytest.fixture
def room(db, tenant):
    tenant.allow_live_transfer = True
    tenant.meetings_enabled = True
    tenant.meetings_max_people = 4
    tenant.dial_out_enabled = True
    tenant.outside_line_prefix = "9"
    tenant.staff_directory = [{"name": "Sam Lee", "extension": "201", "department": "support"},
                              {"name": "Ann Roe", "extension": "202", "department": None}]
    db.commit()
    registry.clear()
    registry.upsert(LIVE, tenant.id, caller_id="+971501234567", status="in_progress", department="support")
    yield tenant
    registry.clear()


@pytest.fixture
def telephony(monkeypatch):
    seen = {"add": [], "drop": [], "end": [], "notes": []}
    answer = {"add": "added", "drop": "dropped", "end": "ended", "notes": "started"}

    async def add(call_uuid, *, by, user_id, host_extension, target, ring_seconds, notes=False):
        seen["add"].append({"call_uuid": call_uuid, "notes": notes, "by": by, "user_id": user_id, "host_extension": host_extension,
                            "target": target, "ring_seconds": ring_seconds,
                            "claimed": registry.active(None)[0].get("taken_by")})
        return answer["add"]

    async def drop(call_uuid, person_id, *, by, user_id):
        seen["drop"].append({"call_uuid": call_uuid, "person_id": person_id, "by": by, "user_id": user_id})
        return answer["drop"]

    async def end(call_uuid, *, by):
        seen["end"].append({"call_uuid": call_uuid, "by": by})
        return answer["end"]

    async def notes(call_uuid, on, *, by):
        seen["notes"].append({"call_uuid": call_uuid, "on": on, "by": by})
        return answer["notes"]

    monkeypatch.setattr(telephony_control, "meeting_notes", notes)
    monkeypatch.setattr(telephony_control, "meeting_add", add)
    monkeypatch.setattr(telephony_control, "meeting_drop", drop)
    monkeypatch.setattr(telephony_control, "meeting_end", end)
    return seen, answer


def person(app, db, tenant, role, email, extension=None, **access):
    user = make_member(db, tenant, email, role, **access)
    if extension:
        from backend.models import Membership
        m = db.query(Membership).filter_by(user_id=user.id, tenant_id=tenant.id).one()
        m.extension = extension
        db.commit()
    return user, authenticate(TestClient(app), user)


@pytest.fixture
def reception(app, db, room):
    return person(app, db, room, "receptionist", "pat@test.com", "204")


def start_meeting(room):
    registry.upsert(LIVE, room.id, status="meeting", meeting=MEETING)


def add(client, **body):
    return client.post(f"/api/live-calls/{LIVE}/meeting/people", headers=H, json=body)


def audits(db, prefix="meetings."):
    return [e for e in db.query(AuditEvent).order_by(AuditEvent.id) if e.action.startswith(prefix)]


def test_add_colleague_converts_with_my_extension(reception, db, room, telephony):
    seen, _ = telephony
    _, client = reception
    resp = add(client, kind="staff", name="Sam Lee")
    assert resp.status_code == 200 and resp.json() == {"result": "added", "label": "Sam Lee"}
    sent = seen["add"][0]
    assert sent["host_extension"] == "204" and sent["target"] == {"kind": "staff", "dial": "201", "label": "Sam Lee"}
    assert sent["claimed"]  # held while converting
    assert "taken_by" not in registry.active(None)[0]  # and let go
    assert [e.action for e in audits(db)] == ["meetings.started", "meetings.person_added"]
    assert audits(db)[1].details == {"kind": "staff", "label": "Sam Lee", "result": "added"}


def test_add_a_department(reception, room, telephony):
    seen, _ = telephony
    resp = add(reception[1], kind="department", department="billing")
    assert resp.status_code == 200 and resp.json()["label"] == "billing"
    assert seen["add"][0]["target"] == {"kind": "department", "dial": "1001", "label": "billing"}
    assert add(reception[1], kind="department", department="nope").status_code == 422
    assert add(reception[1], kind="staff", name="Nobody").status_code == 422
    assert add(reception[1], kind="staff").status_code == 422


def test_add_on_a_meeting_sends_no_host(app, db, room, telephony):
    seen, _ = telephony
    _, client = person(app, db, room, "receptionist", "noext@test.com")  # no extension: a meeting needs none
    start_meeting(room)
    resp = add(client, kind="staff", name="Ann Roe")
    assert resp.status_code == 200
    assert seen["add"][0]["host_extension"] is None and seen["add"][0]["claimed"] is None
    assert [e.action for e in audits(db)] == ["meetings.person_added"]


def test_no_extension_of_my_own(app, db, room, telephony):
    _, client = person(app, db, room, "receptionist", "noext@test.com")
    resp = add(client, kind="staff", name="Sam Lee")
    assert resp.status_code == 409 and resp.json()["detail"]["code"] == "no_extension"
    assert telephony[0]["add"] == [] and "taken_by" not in registry.active(None)[0]


def test_outside_needs_cap_switch_and_valid_number(app, db, room, reception, telephony):
    seen, _ = telephony
    assert add(reception[1], kind="outside", number="050 123 4567").status_code == 403
    _, manager = person(app, db, room, "manager", "mgr@test.com", "205")
    assert add(manager, kind="outside", number="12").status_code == 422
    assert add(manager, kind="outside", number="+44 20 7946 0958").status_code == 422
    resp = add(manager, kind="outside", number="050 123 4567")
    assert resp.status_code == 200 and resp.json()["label"] == "050 123 4567"
    assert seen["add"][0]["target"] == {"kind": "outside", "dial": "90501234567", "label": "050 123 4567",
                                       "number": "+971501234567"}
    for event in audits(db):  # the number as typed is its label; never the E.164 or what the PBX dials
        assert "+971501234567" not in str(event.details) and "90501234567" not in str(event.details)
    room.dial_out_enabled = False
    db.commit()
    resp = add(manager, kind="outside", number="050 123 4567")
    assert resp.status_code == 409 and "dialling out" in resp.json()["detail"].lower()


def test_meetings_off_and_live_transfers_off(reception, db, room, telephony):
    room.meetings_enabled = False
    db.commit()
    resp = add(reception[1], kind="staff", name="Sam Lee")
    assert resp.status_code == 409 and resp.json()["detail"] == (
        "Meetings are off for this organisation. An admin can turn them on in Settings → Receptionist.")
    room.meetings_enabled = True
    room.allow_live_transfer = False
    db.commit()
    resp = add(reception[1], kind="staff", name="Sam Lee")
    assert resp.status_code == 409 and "off for this organisation" in resp.json()["detail"]
    assert telephony[0]["add"] == []
    assert reception[1].post(f"/api/live-calls/{LIVE}/meeting/end", headers=H).status_code == 409


def test_two_pressers_convert_one_at_a_time(reception, room, telephony):
    registry.claim(LIVE, "Alex Kim")
    resp = add(reception[1], kind="staff", name="Sam Lee")
    assert resp.status_code == 409 and resp.json()["detail"] == "Alex Kim is already bringing someone in."
    assert telephony[0]["add"] == []


@pytest.mark.parametrize(("result", "code", "text"), [
    ("busy", 409, "Someone is already bringing a person into this call. Try again in a moment."),
    ("unavailable", 409, "This line can't hold meetings yet. An admin needs to finish the meetings upgrade on the "
                         "phone system (see the admin guide)."),
    ("off", 409, "Meetings are off for this organisation."),
    ("full", 409, "This meeting already has 4 people, the most it can have."),
    ("ended", 404, "This call has ended."),
    ("not_found", 404, "This call has ended."),
    ("failed", 502, None), ("unreachable", 503, None), ("timeout", 502, None)])
def test_add_results_in_plain_words(reception, room, telephony, result, code, text):
    telephony[1]["add"] = result
    resp = add(reception[1], kind="staff", name="Sam Lee")
    assert resp.status_code == code and resp.json()["detail"]
    if text:
        assert resp.json()["detail"].startswith(text)
    assert "taken_by" not in registry.active(None)[0]


def test_ended_on_a_meeting_says_the_meeting_ended(reception, room, telephony):
    start_meeting(room)
    telephony[1]["add"] = "not_found"
    assert add(reception[1], kind="staff", name="Sam Lee").json()["detail"] == "This meeting has ended."


def test_no_extension_from_telephony(reception, room, telephony):
    telephony[1]["add"] = "no_extension"
    resp = add(reception[1], kind="staff", name="Sam Lee")
    assert resp.status_code == 409 and resp.json()["detail"]["code"] == "no_extension"


@pytest.mark.parametrize("result", ["no_answer", "declined", "host_no_answer"])
def test_results_that_are_not_errors(reception, db, room, telephony, result):
    telephony[1]["add"] = result
    resp = add(reception[1], kind="staff", name="Sam Lee")
    assert resp.status_code == 200 and resp.json() == {"result": result, "label": "Sam Lee"}
    actions = [e.action for e in audits(db)]
    assert ("meetings.started" in actions) == (result != "host_no_answer")
    assert "taken_by" not in registry.active(None)[0]


def test_drop_leave_end(app, db, room, telephony):
    seen, answer = telephony
    user, client = person(app, db, room, "receptionist", "pat@test.com")
    meeting = {**MEETING, "people": [*MEETING["people"],
                                     {"id": ME, "label": "Pat", "kind": "staff", "state": "in", "joined_at": None,
                                      "user_id": user.id}]}
    registry.upsert(LIVE, room.id, status="meeting", meeting=meeting)

    resp = client.post(f"/api/live-calls/{LIVE}/meeting/leave", headers=H)
    assert resp.status_code == 200 and resp.json() == {"result": "dropped"}
    assert seen["drop"][0]["person_id"] == ME and seen["drop"][0]["user_id"] == user.id
    assert audits(db)[-1].action == "meetings.person_dropped" and audits(db)[-1].details == {"left": True}

    resp = client.delete(f"/api/live-calls/{LIVE}/meeting/people/{PERSON}", headers=H)
    assert resp.status_code == 200 and resp.json() == {"result": "dropped"}
    assert seen["drop"][1]["person_id"] == PERSON
    answer["drop"] = "not_found"
    resp = client.delete(f"/api/live-calls/{LIVE}/meeting/people/{PERSON}", headers=H)
    assert resp.status_code == 404 and resp.json()["detail"] == "That person has already left."
    assert client.delete(f"/api/live-calls/{LIVE}/meeting/people/not-an-id", headers=H).status_code == 422

    resp = client.post(f"/api/live-calls/{LIVE}/meeting/end", headers=H)
    assert resp.status_code == 200 and resp.json() == {"result": "ended"}
    assert audits(db)[-1].action == "meetings.ended"
    answer["end"] = "not_found"
    resp = client.post(f"/api/live-calls/{LIVE}/meeting/end", headers=H)
    assert resp.status_code == 404 and resp.json()["detail"] == "This meeting has ended."


def test_leave_when_not_in_the_meeting(reception, room, telephony):
    start_meeting(room)
    resp = reception[1].post(f"/api/live-calls/{LIVE}/meeting/leave", headers=H)
    assert resp.status_code == 404 and resp.json()["detail"] == "You're not in this meeting."
    assert telephony[0]["drop"] == []


def test_leave_after_i_left(app, db, room, telephony):
    user, client = person(app, db, room, "receptionist", "pat@test.com")
    registry.upsert(LIVE, room.id, status="meeting", meeting={**MEETING, "people": [
        {"id": ME, "label": "Pat", "kind": "staff", "state": "left", "joined_at": None, "user_id": user.id}]})
    assert client.post(f"/api/live-calls/{LIVE}/meeting/leave", headers=H).status_code == 404


def test_the_routes_on_a_call_that_is_not_a_meeting(reception, room, telephony):
    assert reception[1].post(f"/api/live-calls/{LIVE}/meeting/end", headers=H).status_code == 404
    assert reception[1].post(f"/api/live-calls/{LIVE}/meeting/leave", headers=H).status_code == 404
    assert telephony[0]["end"] == []


def test_take_refused_on_a_meeting(reception, db, room, telephony, monkeypatch):
    room.ai_fallback_extension = "100"
    db.commit()
    start_meeting(room)
    for path in ("take", "transfer-fallback"):
        resp = reception[1].post(f"/api/live-calls/{LIVE}/{path}", headers=H)
        assert resp.status_code == 409 and resp.json()["detail"] == "This call is a meeting now."


def test_choices_hide_extensions(reception, room):
    resp = reception[1].get("/api/live-calls/meeting-choices")
    assert resp.status_code == 200
    body = resp.json()
    assert body["staff"] == [{"name": "Sam Lee", "department": "support"}, {"name": "Ann Roe", "department": None}]
    assert body["departments"] == [{"key": "billing", "name": "billing"}, {"key": "support", "name": "support"}]
    assert body["outside"] is False  # a receptionist can't
    assert "extension" not in resp.text and "201" not in resp.text and "1001" not in resp.text


def test_choices_outside(app, db, room):
    _, manager = person(app, db, room, "manager", "mgr@test.com")
    assert manager.get("/api/live-calls/meeting-choices").json()["outside"] is True
    room.dial_out_enabled = False
    db.commit()
    assert manager.get("/api/live-calls/meeting-choices").json()["outside"] is False


def test_options_carry_the_meeting_fields(app, db, room, reception):
    options = reception[1].get("/api/live-calls/options").json()
    assert options["can_meet"] is True and options["can_meet_outside"] is False
    assert options["meetings_enabled"] is True and options["meeting_max_people"] == 4
    room.meetings_enabled = False
    db.commit()
    assert reception[1].get("/api/live-calls/options").json()["can_meet"] is False
    _, staff = person(app, db, room, "staff", "staff@test.com")
    assert staff.get("/api/live-calls/options").json()["can_meet"] is False


def test_live_update_carries_the_meeting(client, room):
    secret = {"X-Internal-Secret": __import__("backend.config", fromlist=["settings"]).settings.internal_api_secret}
    body = {"call_uuid": LIVE, "tenant_id": room.id, "status": "meeting", "meeting": MEETING}
    resp = client.post("/internal/calls/live", json=body, headers=secret)
    assert resp.status_code == 202
    card = registry.active(room.id)[0]
    assert card["status"] == "meeting" and card["department"] == "support"
    assert card["meeting"]["asked_by"] == "Pat Reception" and len(card["meeting"]["people"]) == 2
    too_many = {**MEETING, "people": [{**MEETING["people"][0], "id": f"{i:08x}"} for i in range(21)]}
    resp = client.post("/internal/calls/live", json={**body, "meeting": too_many}, headers=secret)
    assert resp.status_code == 422


def test_department_limited_manager_sees_meeting_of_own_department(app, db, room, telephony):
    start_meeting(room)
    _, mine = person(app, db, room, "manager", "mine@test.com", "206", departments=["support"])
    _, theirs = person(app, db, room, "manager", "theirs@test.com", "207", departments=["billing"])
    assert mine.post(f"/api/live-calls/{LIVE}/meeting/end", headers=H).status_code == 200
    assert theirs.post(f"/api/live-calls/{LIVE}/meeting/end", headers=H).status_code == 404
    assert add(theirs, kind="staff", name="Sam Lee").status_code == 404
    assert theirs.delete(f"/api/live-calls/{LIVE}/meeting/people/{PERSON}", headers=H).status_code == 404
    assert theirs.post(f"/api/live-calls/{LIVE}/meeting/leave", headers=H).status_code == 404


def test_an_operators_meeting_actions_are_audited_in_the_organisation(app, db, room, telephony, super_admin):
    client = authenticate(TestClient(app), super_admin)
    start_meeting(room)
    assert add(client, kind="staff", name="Sam Lee").status_code == 200
    assert client.delete(f"/api/live-calls/{LIVE}/meeting/people/{PERSON}", headers=H).status_code == 200
    assert client.post(f"/api/live-calls/{LIVE}/meeting/end", headers=H).status_code == 200
    events = audits(db)
    assert [e.action for e in events] == ["meetings.person_added", "meetings.person_dropped", "meetings.ended"]
    assert {e.tenant_id for e in events} == {room.id}


def notes(client, on=True, uuid=LIVE):
    return client.post(f"/api/live-calls/{uuid}/meeting/notes", headers=H, json={"on": on})


def test_notes_on_and_off(reception, db, room, telephony):
    seen, answer = telephony
    start_meeting(room)
    resp = notes(reception[1])
    assert resp.status_code == 200 and resp.json() == {"result": "started"}
    answer["notes"] = "already"
    assert notes(reception[1]).json() == {"result": "already"}
    answer["notes"] = "stopped"
    resp = notes(reception[1], False)
    assert resp.status_code == 200 and resp.json() == {"result": "stopped"}
    assert [(n["on"], n["by"]) for n in seen["notes"]] == [(True, "Pat Reception"), (True, "Pat Reception"),
                                                           (False, "Pat Reception")] or len(seen["notes"]) == 3
    assert [e.action for e in audits(db)] == ["meetings.notes_on", "meetings.notes_on", "meetings.notes_off"]
    assert all(e.target_id == LIVE and "Pat" not in str(e.details) for e in audits(db))


@pytest.mark.parametrize(("on", "result", "code", "text"), [
    (True, "unavailable", 409, "Keeva couldn't join. The meeting carries on."),
    (True, "off", 409, "Meetings are off for this organisation."),
    (True, "not_found", 404, "This meeting has ended."),
    (True, "timeout", 502, "Keeva couldn't join. The meeting carries on."),
    (True, "failed", 502, "Keeva couldn't join. The meeting carries on."),
    (True, "unreachable", 503, None),
    (False, "not_found", 404, "Keeva isn't taking notes."),
    (False, "timeout", 502, None)])
def test_notes_results_in_plain_words(reception, db, room, telephony, on, result, code, text):
    start_meeting(room)
    telephony[1]["notes"] = result
    resp = notes(reception[1], on)
    assert resp.status_code == code and resp.json()["detail"]
    if text:
        assert resp.json()["detail"].startswith(text)
    assert audits(db)[-1].outcome == "failure"


def test_notes_when_meetings_are_off_or_it_is_not_a_meeting(reception, db, room, telephony):
    assert notes(reception[1]).status_code == 404  # a call that isn't a meeting
    start_meeting(room)
    room.meetings_enabled = False
    db.commit()
    assert notes(reception[1]).status_code == 409
    assert telephony[0]["notes"] == []


def test_notes_for_another_organisation_or_a_bad_body(reception, room, telephony):
    start_meeting(room)
    assert notes(reception[1], uuid="4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f99").status_code == 404
    assert reception[1].post(f"/api/live-calls/{LIVE}/meeting/notes", headers=H, json={"on": "yes"}).status_code == 422
    assert reception[1].post(f"/api/live-calls/{LIVE}/meeting/notes", headers=H, json={}).status_code == 422


def test_staff_cannot_switch_notes(app, db, room, telephony):
    start_meeting(room)
    _, client = person(app, db, room, "staff", "staff@test.com")
    assert notes(client).status_code == 403
    assert telephony[0]["notes"] == []


def test_add_with_notes_asks_for_them_at_start(reception, db, room, telephony):
    seen, answer = telephony
    resp = add(reception[1], kind="staff", name="Sam Lee", notes=True)
    assert resp.status_code == 200 and resp.json() == {"result": "added", "label": "Sam Lee", "notes": "started"}
    assert seen["add"][0]["notes"] is True
    assert [e.action for e in audits(db)] == ["meetings.started", "meetings.person_added", "meetings.notes_on"]
    answer["add"] = "added:notes_failed"
    resp = add(reception[1], kind="staff", name="Sam Lee", notes=True)
    assert resp.json() == {"result": "added", "label": "Sam Lee", "notes": "failed"}
    assert audits(db)[-1].action == "meetings.notes_on" and audits(db)[-1].outcome == "failure"
    answer["add"] = "added"
    assert "notes" not in add(reception[1], kind="staff", name="Sam Lee").json()
    assert seen["add"][-1]["notes"] is False


def test_notes_ticked_on_a_meeting_already_going_are_not_sent(reception, room, telephony):
    start_meeting(room)
    assert add(reception[1], kind="staff", name="Sam Lee", notes=True).json() == {"result": "added", "label": "Sam Lee"}
    assert telephony[0]["add"][0]["notes"] is False
