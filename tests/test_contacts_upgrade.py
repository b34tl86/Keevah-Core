"""The upgrade that adds contacts' new details and marks the ones to keep (#68)."""
from sqlalchemy import create_engine, text

from backend.database import run_migrations

NEW_COLUMNS = {"kept", "company", "email", "job_title", "notes", "say_as", "number_labels", "suggested_say_as",
               "dismissed_say_as"}


def _old_contacts_db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE tenants (id INTEGER PRIMARY KEY, name VARCHAR)"))
        conn.execute(text("CREATE TABLE contacts (id INTEGER PRIMARY KEY, tenant_id INTEGER, name VARCHAR(80),"
                          " number VARCHAR(16), source VARCHAR(10) NOT NULL DEFAULT 'admin', times_dialled INTEGER,"
                          " last_called_at DATETIME, times_called INTEGER NOT NULL DEFAULT 0, suggested_name VARCHAR(80),"
                          " dismissed_name VARCHAR(80), other_numbers JSON)"))
        for i, source in enumerate(("admin", "dial_out", "call"), start=1):
            conn.execute(text("INSERT INTO contacts (id, tenant_id, name, number, source, times_dialled)"
                              " VALUES (:id, 1, :n, :num, :s, 0)"), {"id": i, "n": source, "num": f"+97150000000{i}", "s": source})
    return engine


def test_the_upgrade_keeps_hand_added_and_dialled_contacts_and_not_call_saved_ones(tmp_path):
    engine = _old_contacts_db(tmp_path)
    run_migrations(engine)
    with engine.connect() as conn:
        kept_by_source = {s: bool(k) for s, k in conn.execute(text("SELECT source, kept FROM contacts"))}
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(contacts)"))}
    assert kept_by_source == {"admin": True, "dial_out": True, "call": False}
    assert NEW_COLUMNS <= columns


def test_the_upgrade_runs_twice_and_does_not_keep_a_contact_that_was_let_go(tmp_path):
    engine = _old_contacts_db(tmp_path)
    run_migrations(engine)
    with engine.begin() as conn:
        conn.execute(text("UPDATE contacts SET kept = 0 WHERE source = 'admin'"))
    run_migrations(engine)  # the backfill happens once, when the column is added
    with engine.connect() as conn:
        assert conn.execute(text("SELECT kept FROM contacts WHERE source = 'admin'")).scalar() == 0
