import threading

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from backend import database
from backend.database import BUSY_TIMEOUT_MS, get_engine, utcnow
from backend.models import CallLog, Disposition, Speaker, Tenant, Transcript, User, UserRole
from backend.services.crypto import decrypt_value, encrypt_value


def test_create_tenant(db):
    t = Tenant(
        name="Acme Corp", subdomain="acme", pbx_host="192.168.1.1",
        ami_username="admin", ami_password_enc="enc",
        ai_persona_prompt="You are...", ai_fallback_extension="0",
        department_extensions={"billing": "1001"},
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    assert t.id is not None
    assert t.created_at is not None
    assert t.pbx_port == 5038
    assert t.is_active is True
    assert t.department_extensions == {"billing": "1001"}


def test_create_user_with_role(db):
    u = User(email="admin@test.com", hashed_password="hashed", full_name="Admin User", role=UserRole.admin)
    db.add(u)
    db.commit()
    assert u.role == UserRole.admin
    assert u.tenant_id is None
    assert u.session_version == 0


def test_create_call_log_with_transcript(db, tenant):
    cl = CallLog(
        tenant_id=tenant.id, caller_id="+15551234567", disposition=Disposition.completed,
        duration_seconds=120, started_at=utcnow(),
    )
    db.add(cl)
    db.commit()
    tr = Transcript(call_log_id=cl.id, speaker=Speaker.ai, text="Hello", timestamp_ms=0)
    db.add(tr)
    db.commit()
    db.refresh(cl)
    assert tr.call_log_id == cl.id
    assert cl.transfer_warm is False
    assert [t.text for t in cl.transcripts] == ["Hello"]


def test_transcript_text_and_summary_encrypted_at_rest(db, tenant):
    cl = CallLog(
        tenant_id=tenant.id, caller_id="+1555", disposition=Disposition.completed,
        started_at=utcnow(), ai_summary="Caller asked about invoice 42",
        action_items=["Call back John"],
    )
    db.add(cl)
    db.commit()
    db.add(Transcript(call_log_id=cl.id, speaker=Speaker.caller, text="My card number is secret", timestamp_ms=5))
    db.commit()

    raw_text = db.execute(text("SELECT text FROM transcripts")).scalar_one()
    raw_summary, raw_items = db.execute(text("SELECT ai_summary, action_items FROM call_logs")).one()
    assert "secret" not in raw_text
    assert decrypt_value(raw_text) == "My card number is secret"
    assert "invoice" not in raw_summary
    assert "John" not in raw_items

    db.expire_all()
    loaded = db.get(CallLog, cl.id)
    assert loaded.ai_summary == "Caller asked about invoice 42"
    assert loaded.action_items == ["Call back John"]


def test_foreign_keys_enforced(db):
    db.add(CallLog(tenant_id=9999, caller_id="x", disposition=Disposition.abandoned, started_at=utcnow()))
    with pytest.raises(IntegrityError):
        db.commit()


def test_file_database_uses_wal(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path / 'wal.db'}")
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"
    engine.dispose()


def test_file_database_waits_for_a_lock(tmp_path, monkeypatch):
    real = database.create_engine
    monkeypatch.setattr(database, "create_engine", lambda url, **kw: real(  # sqlite3 itself waits 0 s
        url, **{**kw, "connect_args": {**kw.get("connect_args", {}), "timeout": 0}}))
    engine = database.get_engine(f"sqlite:///{tmp_path / 'busy.db'}")
    with engine.begin() as conn:
        assert conn.execute(text("PRAGMA busy_timeout")).scalar() == BUSY_TIMEOUT_MS == 5000
        conn.execute(text("CREATE TABLE t (x INTEGER)"))
    holder = engine.raw_connection()
    holder.cursor().execute("BEGIN IMMEDIATE")  # another writer holds the lock for 0.3 s
    threading.Timer(0.3, holder.commit).start()
    with engine.begin() as conn:  # waits for it instead of "database is locked"
        conn.execute(text("INSERT INTO t VALUES (1)"))
    holder.close()
    engine.dispose()


def test_encrypt_value_round_trip_and_nondeterministic():
    a = encrypt_value("same")
    b = encrypt_value("same")
    assert a != b
    assert decrypt_value(a) == decrypt_value(b) == "same"
