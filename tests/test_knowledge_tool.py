from sqlalchemy import select

from backend.models import CallLog, KnowledgeQuestion
from tests.test_internal_router import SECRET, UUID, _ingest_payload


def _post(client, tenant, **overrides):
    return client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", headers=SECRET,
                       json=_ingest_payload(**overrides))


def test_ingest_records_unanswered_questions_redacted(client, db, tenant):
    resp = _post(client, tenant, disposition="transferred",
                 unanswered_questions=["is order 4471 shipped for +971 50 412 8890", "!!!"])
    assert resp.status_code == 201
    rows = db.scalars(select(KnowledgeQuestion).where(KnowledgeQuestion.tenant_id == tenant.id)).all()
    assert len(rows) == 1
    q = rows[0]
    assert q.display_text == "is order … shipped for …"
    assert q.times_asked == 1 and q.last_outcome == "transferred"
    assert db.scalar(select(CallLog).where(CallLog.call_uuid == UUID)) is not None


def test_asking_again_increments_and_reopens(client, db, tenant):
    _post(client, tenant, unanswered_questions=["Does the X-200 ship to Oman?"])
    q = db.scalar(select(KnowledgeQuestion))
    q.dismissed_at = q.first_asked_at
    db.commit()
    other_uuid = "5f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f61"
    _post(client, tenant, call_uuid=other_uuid, disposition="voicemail",
          unanswered_questions=["does the x-200 ship to oman"])
    db.expire_all()
    q = db.scalar(select(KnowledgeQuestion))
    assert q.times_asked == 2 and q.dismissed_at is None and q.last_outcome == "voicemail"


def test_a_replayed_call_does_not_count_its_questions_twice(client, db, tenant):
    for _ in range(2):
        _post(client, tenant, unanswered_questions=["Does the X-200 ship to Oman?"])
    assert db.scalar(select(KnowledgeQuestion)).times_asked == 1
