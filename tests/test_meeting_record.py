"""Meetings (#57), storage: a Meeting is the call's own row, with a Meetings filter and an audit line when it ended
by itself."""
import csv
import io
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.config import settings
from backend.models import AuditEvent, CallLog
from tests.conftest import authenticate

SECRET = {"X-Internal-Secret": settings.internal_api_secret}


def _meeting(end_reason="last_left", **over):
    return {
        "asked_by": "Sam Lee", "asked_by_user_id": 7, "via": "dashboard",
        "started_at": "2026-12-08T10:00:00", "ended_at": "2026-12-08T10:09:00", "end_reason": end_reason,
        "ended_by": None,
        "people": [
            {"label": "Caller", "kind": "caller", "number": "+971501234567", "outcome": "joined",
             "joined_at": "2026-12-08T10:00:00", "left_at": "2026-12-08T10:09:00"},
            {"label": "Billing", "kind": "department", "added_by": "Sam Lee", "outcome": "joined",
             "joined_at": "2026-12-08T10:02:00", "left_at": "2026-12-08T10:08:00"},
        ],
        **over,
    }


def _ingest(client, tenant, expect=201, **body):
    payload = {"call_uuid": str(uuid.uuid4()), "caller_id": "+971501234567", "disposition": "completed",
               "started_at": "2026-12-08T10:00:00", "duration_seconds": 540, **body}
    response = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", json=payload, headers=SECRET)
    assert response.status_code == expect, response.text
    return response


def _audits(db):
    db.expire_all()
    return list(db.scalars(select(AuditEvent).where(AuditEvent.action == "meetings.ended")))


def test_ingest_stores_a_meeting(client, admin_client, db, tenant):
    created = _ingest(client, tenant, kind="meeting", meeting=_meeting()).json()
    row = db.scalars(select(CallLog)).one()
    assert row.kind == "meeting"
    assert row.meeting["people"][1]["outcome"] == "joined"
    assert created["kind"] == "meeting"
    detail = admin_client.get(f"/api/call-logs/{row.id}").json()
    assert detail["kind"] == "meeting"
    assert detail["meeting"]["asked_by"] == "Sam Lee"
    assert detail["meeting"]["people"][1]["label"] == "Billing"


def test_meeting_kind_needs_a_record(client, tenant):
    _ingest(client, tenant, expect=422, kind="meeting")
    _ingest(client, tenant, expect=422, kind="call", meeting=_meeting())


@pytest.mark.parametrize("change", [
    {"people": [{"label": "", "kind": "caller", "outcome": "joined"}]},
    {"people": [{"label": "X", "kind": "caller", "outcome": "joined", "number": "abc"}]},
    {"people": [{"label": "X", "kind": "robot", "outcome": "joined"}]},
    {"people": [{"label": "X", "kind": "caller", "outcome": "joined"}] * 31},
    {"via": "carrier-pigeon"},
])
def test_a_bad_meeting_record_is_refused(client, tenant, change):
    _ingest(client, tenant, expect=422, kind="meeting", meeting=_meeting(**change))


def test_plain_calls_are_kind_call(client, admin_client, db, tenant):
    _ingest(client, tenant)
    row = db.scalars(select(CallLog)).one()
    assert row.kind == "call" and row.meeting is None
    assert admin_client.get(f"/api/call-logs/{row.id}").json()["kind"] == "call"


def test_meetings_filter(client, admin_client, tenant):
    _ingest(client, tenant, caller_name="Plain")
    _ingest(client, tenant, caller_name="Meet", kind="meeting", meeting=_meeting())
    listed = admin_client.get("/api/call-logs?meetings=true").json()
    assert [item["caller_name"] for item in listed["items"]] == ["Meet"]
    assert len(admin_client.get("/api/call-logs").json()["items"]) == 2
    assert len(admin_client.get("/api/call-logs?meetings=").json()["items"]) == 2
    rows = list(csv.DictReader(io.StringIO(admin_client.get("/api/call-logs/export?meetings=true").text)))
    assert [row["caller_name"] for row in rows] == ["Meet"]


def test_meetings_filter_respects_departments(client, lead, tenant, app):
    _ingest(client, tenant, kind="meeting", meeting=_meeting(), department_noted="billing")
    _ingest(client, tenant, kind="meeting", meeting=_meeting(), department_noted="support")
    limited = authenticate(TestClient(app), lead)
    listed = limited.get("/api/call-logs?meetings=true").json()
    assert len(listed["items"]) == 1


def test_ingest_audits_a_meeting_that_ended_by_itself(client, db, tenant):
    call_uuid = str(uuid.uuid4())
    _ingest(client, tenant, call_uuid=call_uuid, kind="meeting", meeting=_meeting("last_left"))
    (event,) = _audits(db)
    assert event.tenant_id == tenant.id and event.target_type == "call" and event.target_id == call_uuid
    assert event.details == {"reason": "last_left", "people": 2}
    _ingest(client, tenant, expect=200, call_uuid=call_uuid, kind="meeting", meeting=_meeting("last_left"))
    assert len(_audits(db)) == 1
    _ingest(client, tenant, kind="meeting", meeting=_meeting("ended", ended_by="Sam Lee"))
    _ingest(client, tenant)
    assert len(_audits(db)) == 1
    _ingest(client, tenant, kind="meeting", meeting=_meeting("lost"))
    assert len(_audits(db)) == 2


def test_record_carries_via_and_notes_fields(client, admin_client, db, tenant):
    meeting = _meeting(via="phone", asked_by_extension="1001", notes=True, notes_started_at="2026-12-08T10:01:00",
                       notes_ended_reason="asked", email="sent")  # the server decides it, below
    meeting["people"].append({"label": "Keeva", "kind": "keeva", "outcome": "joined",
                              "joined_at": "2026-12-08T10:01:00", "left_at": "2026-12-08T10:08:00"})
    _ingest(client, tenant, kind="meeting", meeting=meeting)
    row = db.scalars(select(CallLog)).one()
    detail = admin_client.get(f"/api/call-logs/{row.id}").json()["meeting"]
    assert detail["via"] == "phone" and detail["asked_by_extension"] == "1001" and detail["notes"] is True
    assert detail["notes_ended_reason"] == "asked" and detail["email"] == "no_address"  # no one to send to: the job set it
    assert detail["people"][2]["kind"] == "keeva"
    _ingest(client, tenant, expect=422, kind="meeting", meeting=_meeting(email="maybe"))
