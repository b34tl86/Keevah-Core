"""Back up now's choices (issue #25): one organisation or everything, to the location, for download or both, a label,
and keeping a backup out of retention; progress, the list's records, downloads, pins, the checks before starting,
and what each leaves in the audit log.

As in test_backup.py, everything runs on fake installations in temporary folders, and age keys are made per test.
The organisation archive is built from a real Keevah database (the models' own tables) holding two organisations, so
the test can show nothing of the other one, nor of the platform, ends up in it.
"""
import hashlib
import io
import json
import os
import sqlite3
import tarfile
import time
from datetime import timedelta

import pyrage
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import Base, get_engine
from backend.models import (
    AuditEvent,
    BackupRecord,
    BrandFont,
    BrandLogo,
    CallLog,
    Contact,
    Disposition,
    MemberRole,
    Membership,
    NameSound,
    Speaker,
    SystemSetting,
    Tenant,
    Transcript,
    User,
    UserFactor,
    UserRole,
    UserSession,
)
from backend.services.backup import archive, restore, runner
from backend.services.backup.targets import FolderTarget, archive_name, org_archive_name
from backend.services.crypto import encrypt_value
from scripts import restore_backup
from tests.test_backup import (  # noqa: F401  (fixtures)
    NOW,
    closed_port,
    configured,
    factory,
    fake_free,
    folder,
    identity,
    key_file,
    live,
    make_install,
    recipient,
)

H = {"X-CSRF-Token": "test-csrf-token"}
# Made-up values belonging to the other organisation, the operators or the platform: never in Alpha's archive.
OTHERS = (b"bravo-persona-marker", b"bravo-only@example.com", b"bravo-contact-marker", b"bravo-knowledge-body",
          b"platform-secret-marker", b"operator@example.com", b"hash-of-alpha-password", b"factor-secret-marker",
          b"fake-gemini-key-for-tests", b"bravo-dead-letter")


@pytest.fixture
def age_identity(identity):
    return identity


def org_options(org, **kw) -> runner.BackupOptions:
    return runner.BackupOptions(organisation=org, user_id=kw.pop("user_id", None),
                                user_name=kw.pop("user_name", "Root"), **kw)


@pytest.fixture
def two_orgs(tmp_path):
    """A Keevah installation whose database has the real tables: Alpha and Bravo, an operator, someone in both,
    platform settings with a secret, sessions and an authenticator, knowledge files and unsaved call records."""
    root = tmp_path / "server"
    root.mkdir()
    sources = make_install(root)
    os.remove(sources.database)
    engine = get_engine(f"sqlite:///{sources.database}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        def org(name, sub, persona):
            t = Tenant(name=name, subdomain=sub, pbx_host="127.0.0.1", ami_username="ami", ami_password_enc="enc",
                       ai_persona_prompt=persona, ai_fallback_extension="100")
            db.add(t)
            db.flush()
            return t

        alpha = org("Alpha Ltd", "alpha", "alpha-persona")
        bravo = org("Bravo Secret Org", "bravo", "bravo-persona-marker")
        operator = User(email="operator@example.com", hashed_password="hash-of-operator", full_name="Op",
                        role=UserRole.super_admin)
        alice = User(email="alice@alpha.example", hashed_password="hash-of-alpha-password", full_name="Alice",
                     role=UserRole.member, tenant_id=alpha.id)
        both = User(email="both@example.com", hashed_password="hash-of-both", full_name="Both",
                    role=UserRole.member, tenant_id=bravo.id)
        bob = User(email="bravo-only@example.com", hashed_password="hash-of-bravo", full_name="Bob",
                   role=UserRole.member, tenant_id=bravo.id)
        db.add_all([operator, alice, both, bob])
        db.flush()
        db.add_all([Membership(user_id=alice.id, tenant_id=alpha.id, role=MemberRole.owner),
                    Membership(user_id=both.id, tenant_id=alpha.id, role=MemberRole.staff),
                    Membership(user_id=both.id, tenant_id=bravo.id, role=MemberRole.admin),
                    Membership(user_id=bob.id, tenant_id=bravo.id, role=MemberRole.owner)])
        for t, marker in ((alpha, "alpha-contact"), (bravo, "bravo-contact-marker")):
            db.add(Contact(tenant_id=t.id, name=marker, number="+971501234567", created_by="x"))
            db.add(NameSound(tenant_id=t.id, name=marker, say_as=f"{marker}-say", created_by="x"))
            db.add(BrandLogo(tenant_id=t.id, variant="light", content_type="image/png", data=f"{marker}-logo".encode()))
            db.add(BrandFont(tenant_id=t.id, slot="400", data=f"{marker}-font".encode(), sha256="ab" * 32,
                             weight_min=400, weight_max=400, filename=f"{marker}.woff2"))
            call = CallLog(tenant_id=t.id, caller_id="+971500000000", disposition=Disposition.completed,
                           started_at=NOW)
            db.add(call)
            db.flush()
            db.add(Transcript(call_log_id=call.id, speaker=Speaker.caller, text=f"{marker} said hello"))
            db.add(AuditEvent(action="tenant.updated", tenant_id=t.id, details={"note": marker}))
        db.add(AuditEvent(action="system.changed", tenant_id=None, details={"note": "platform-secret-marker"}))
        db.add(SystemSetting(key="email_settings", value={"smtp_password": "platform-secret-marker"}))
        db.add(UserSession(id="s" * 32, user_id=alice.id, current_jti="j" * 32, expires_at=NOW))
        db.add(UserFactor(user_id=alice.id, kind="totp", secret_enc="factor-secret-marker"))
        db.commit()
        ids = {"alpha": alpha.id, "bravo": bravo.id, "alice": alice.id, "both": both.id, "bob": bob.id,
               "operator": operator.id}
    engine.dispose()
    for tid, body in ((ids["alpha"], b"alpha-knowledge-body"), (ids["bravo"], b"bravo-knowledge-body")):
        path = sources.knowledge / str(tid) / "7" / "original.pdf.enc"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    for tid, name in ((ids["alpha"], "alpha-call.json.enc"), (ids["bravo"], "bravo-dead-letter.json.enc")):
        record = {"tenant_id": tid, "payload": {"note": name}}
        (sources.failed_ingest / name).write_text(encrypt_value(json.dumps(record)), encoding="utf-8")
    alpha_org = archive.Organisation(ids["alpha"], "Alpha Ltd", "alpha")
    return sources, ids, alpha_org


def unpack(sealed, age_identity, dest):
    plain = pyrage.decrypt(sealed.read_bytes(), [age_identity])
    with tarfile.open(fileobj=io.BytesIO(plain), mode="r:gz") as tar:
        members = {m.name: tar.extractfile(m).read() for m in tar.getmembers() if m.isfile()}
    dest.mkdir()
    (dest / "database.db").write_bytes(members["database.db"])
    return plain, members, json.loads(members[archive.MANIFEST])


def rows(db_path, sql):
    con = sqlite3.connect(db_path)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


# ------------------------------------------------------------------ what a backup of one organisation holds


def test_every_table_is_either_kept_by_organisation_or_left_out():
    tables = set(Base.metadata.tables)
    assert tables == set(archive.ORG_ROWS) | archive.ORG_LEFT_OUT
    assert not set(archive.ORG_ROWS) & archive.ORG_LEFT_OUT


def test_an_organisation_backup_holds_its_data_and_nothing_of_anyone_else(two_orgs, tmp_path, recipient,
                                                                         age_identity, factory):
    sources, ids, alpha = two_orgs
    target = FolderTarget(tmp_path / "out")
    (tmp_path / "out").mkdir()

    result = runner.run_backup(factory, target, NOW, sources=sources, recipient=recipient,
                               manual=org_options(alpha, label="Before the move"))

    assert result.ok, result.detail
    assert result.name == org_archive_name("alpha", NOW) and target.list() == [result.name]
    sealed = tmp_path / "out" / result.name
    assert hashlib.sha256(sealed.read_bytes()).hexdigest() == result.sha256
    plain, members, manifest = unpack(sealed, age_identity, tmp_path / "unpacked")
    for marker in OTHERS:  # not in any file, nor in the database's free pages
        assert marker not in plain and all(marker not in body for body in members.values()), marker
    assert manifest["scope"] == "organisation" and manifest["version"] == archive.ORG_MANIFEST_VERSION
    assert manifest["organisation"] == {"id": ids["alpha"], "name": "Alpha Ltd", "subdomain": "alpha"}
    alphas = {f"knowledge/{p.relative_to(sources.knowledge).as_posix()}" for p in archive._files_under(
        sources.knowledge / str(ids["alpha"]))}
    assert len(alphas) == 2 and set(members) == {archive.MANIFEST, "database.db", *alphas,
                                                 "failed_ingest/alpha-call.json.enc"}  # no .env, no keys
    db = tmp_path / "unpacked" / "database.db"
    assert rows(db, "SELECT id, name FROM tenants") == [(ids["alpha"], "Alpha Ltd")]
    assert sorted(rows(db, "SELECT email, hashed_password FROM users")) == [
        ("alice@alpha.example", ""), ("both@example.com", "")]  # its people, never an operator; no passwords
    assert rows(db, f"SELECT count(*) FROM memberships WHERE tenant_id != {ids['alpha']}") == [(0,)]
    assert rows(db, "SELECT name FROM contacts") == [("alpha-contact",)]
    assert rows(db, "SELECT say_as FROM name_sounds") == [("alpha-contact-say",)]  # #68
    assert rows(db, "SELECT variant, data FROM brand_logos") == [("light", b"alpha-contact-logo")]  # #22
    assert rows(db, "SELECT slot, data FROM brand_fonts") == [("400", b"alpha-contact-font")]  # #22: uploaded fonts
    assert rows(db, "SELECT count(*) FROM transcripts") == [(1,)]
    assert rows(db, "SELECT count(*) FROM call_logs") == [(1,)]
    for table in ("system_settings", "user_sessions", "user_factors", "backup_records"):
        assert rows(db, f"SELECT count(*) FROM {table}") == [(0,)], table
    assert rows(db, "SELECT tenant_id FROM audit_events") == [(ids["alpha"],)]
    assert rows(db, "PRAGMA integrity_check") == [("ok",)]
    assert "this organisation's data only" in result.detail


def test_an_organisation_backup_is_refused_by_every_restore(two_orgs, tmp_path, recipient, age_identity, factory,
                                                           monkeypatch):
    sources, _ids, alpha = two_orgs
    (tmp_path / "out").mkdir()
    target = FolderTarget(tmp_path / "out")
    result = runner.run_backup(factory, target, NOW, sources=sources, recipient=recipient, manual=org_options(alpha))
    sealed = tmp_path / "out" / result.name

    # The restore script, on any machine.
    other = tmp_path / "elsewhere"
    other.mkdir()
    (other / ".env").write_text(f"BACKEND_URL=http://127.0.0.1:{closed_port()}\n")
    err = io.StringIO()
    monkeypatch.setattr("sys.stderr", err)
    assert restore_backup.main([str(sealed), "--root", str(other)], stdin=io.StringIO(key_file(age_identity))) == 1
    assert archive.ORG_RESTORE_REFUSED in err.getvalue()
    assert not (other / "keevah.db").exists()

    # The dashboard: an upload is refused once it's opened, a listed one before.
    plain = tmp_path / "plain.tar.gz"
    plain.write_bytes(pyrage.decrypt(sealed.read_bytes(), [age_identity]))
    with pytest.raises(archive.ArchiveError, match="one organisation"):
        archive.read_verified(plain, tmp_path / "check")
    with pytest.raises(restore.RestoreRefused, match="Restoring a single organisation isn't available yet"):
        restore.verify(None, upload_id=None, backup_name=result.name, key_text=key_file(age_identity))


# ------------------------------------------------------------------ records, retention and keeping


def test_a_kept_backup_outlives_retention_and_the_list_says_who_and_why(live, factory, configured, recipient,
                                                                       super_admin, super_admin_client, db):
    target = FolderTarget(configured)
    kept = runner.run_backup(factory, None, NOW, sources=live, manual=runner.BackupOptions(
        label="Before moving to the new server", keep=True, user_id=super_admin.id, user_name="Root"),
        trigger="requested")
    assert kept.ok
    for hours in range(1, 5):
        assert runner.run_backup(factory, None, NOW + timedelta(hours=hours), sources=live, keep=2).ok
    names = target.list()
    assert kept.name in names and len(names) == 3  # the kept one, and the last two by the rule

    body = super_admin_client.get("/api/system/backups/list").json()
    assert body["kept"] == 1 and body["kept_max"] == runner.KEPT_MAX
    item = next(i for i in body["items"] if i["name"] == kept.name)
    assert item | {"at": None, "size_bytes": None} == {
        "name": kept.name, "at": None, "size_bytes": None, "ok": True, "trigger": "requested", "manual": True,
        "label": "Before moving to the new server", "by": "Root", "kept": True, "scope": "everything",
        "organisation": None, "sha256": kept.sha256}
    scheduled = next(i for i in body["items"] if i["name"] != kept.name)
    assert scheduled["manual"] is False and scheduled["kept"] is False and scheduled["label"] is None

    resp = super_admin_client.delete(f"/api/system/backups/archives/{kept.name}/keep", headers=H)
    assert resp.status_code == 200 and resp.json() == {"kept": False}
    assert runner.run_backup(factory, None, NOW + timedelta(hours=6), sources=live, keep=2).ok
    assert kept.name not in target.list()  # back under retention once unpinned
    super_admin_client.get("/api/system/backups/list")
    assert db.scalars(select(BackupRecord).where(BackupRecord.name == kept.name)).all() == []  # its record went too
    [unpinned] = db.scalars(select(AuditEvent).where(AuditEvent.action == "backup.unpinned")).all()
    assert unpinned.actor_id == super_admin.id and unpinned.details["label"] == "Before moving to the new server"


def test_an_archive_without_a_record_shows_as_scheduled_and_can_be_kept(configured, super_admin_client, db):
    name = archive_name(NOW)
    (configured / name).write_bytes(b"made before records existed")

    [item] = super_admin_client.get("/api/system/backups/list").json()["items"]
    assert (item["manual"], item["label"], item["kept"], item["by"]) == (False, None, False, None)

    assert super_admin_client.put(f"/api/system/backups/archives/{name}/keep", headers=H).json() == {"kept": True}
    [record] = db.scalars(select(BackupRecord)).all()
    assert record.kept and record.name == name and record.location == f"the backup folder {configured}"
    assert len(db.scalars(select(AuditEvent).where(AuditEvent.action == "backup.kept")).all()) == 1
    missing = super_admin_client.put(f"/api/system/backups/archives/{archive_name(NOW + timedelta(1))}/keep",
                                     headers=H)
    assert missing.status_code == 404
    assert super_admin_client.put("/api/system/backups/archives/..%2Fsecret/keep", headers=H).status_code in (400, 404)


def test_no_more_than_ten_kept(configured, super_admin_client, db):
    for n in range(runner.KEPT_MAX + 1):
        (configured / archive_name(NOW + timedelta(minutes=n))).write_bytes(b"x")
    for n in range(runner.KEPT_MAX):
        name = archive_name(NOW + timedelta(minutes=n))
        assert super_admin_client.put(f"/api/system/backups/archives/{name}/keep", headers=H).status_code == 200
    resp = super_admin_client.put(f"/api/system/backups/archives/{archive_name(NOW + timedelta(minutes=10))}/keep",
                                  headers=H)
    assert resp.status_code == 409 and "Unpin one" in resp.json()["detail"]
    assert super_admin_client.post("/api/system/backups/run", headers=H, json={"keep": True}).status_code == 409


def test_retention_counts_an_organisations_backups_apart(two_orgs, tmp_path, recipient, factory):
    sources, _ids, alpha = two_orgs
    out = tmp_path / "out"
    out.mkdir()
    target = FolderTarget(out)
    for hours in range(3):
        assert runner.run_backup(factory, target, NOW + timedelta(hours=hours), sources=sources,
                                 recipient=recipient, keep=2).ok
    org = runner.run_backup(factory, target, NOW + timedelta(hours=4), sources=sources, recipient=recipient,
                            keep=2, manual=org_options(alpha))
    assert org.ok
    assert target.list() == [archive_name(NOW + timedelta(hours=1)), archive_name(NOW + timedelta(hours=2)),
                             org.name]  # sorted by time, the organisation's took no place of the server's


# ------------------------------------------------------------------ downloads


def test_download_only_waits_for_one_download_then_goes(live, factory, configured, recipient, super_admin,
                                                         super_admin_client, db):
    result = runner.run_backup(factory, None, NOW, sources=live, trigger="requested",
                               manual=runner.BackupOptions(destination="download", user_id=super_admin.id))
    assert result.ok and "ready to download" in result.detail
    assert list(configured.iterdir()) == []  # nothing in the backup location
    waiting = runner.waiting_download(result.name)
    assert waiting is not None and oct(waiting.stat().st_mode & 0o777) == "0o600"
    assert oct(runner.downloads_dir().stat().st_mode & 0o777) == "0o700"

    status = super_admin_client.get("/api/system/backups").json()
    assert status["last"]["download"]["name"] == result.name and status["last"]["download"]["sha256"] == result.sha256
    resp = super_admin_client.get(f"/api/system/backups/archives/{result.name}/download")
    assert resp.status_code == 200
    assert resp.headers["X-Checksum-SHA256"] == result.sha256 == hashlib.sha256(resp.content).hexdigest()
    assert f'filename="{result.name}"' in resp.headers["Content-Disposition"]
    assert resp.headers["Content-Disposition"].startswith("attachment")
    assert runner.waiting_download(result.name) is None  # sent once, then removed
    assert super_admin_client.get("/api/system/backups").json()["last"]["download"] is None
    [event] = db.scalars(select(AuditEvent).where(AuditEvent.action == "backup.downloaded")).all()
    assert event.actor_id == super_admin.id and event.details["sha256"] == result.sha256


def test_a_backup_made_for_both_is_saved_and_downloadable(live, factory, configured, recipient,
                                                          super_admin_client):
    result = runner.run_backup(factory, None, NOW, sources=live, manual=runner.BackupOptions(destination="both"))
    assert result.ok and (configured / result.name).is_file() and runner.waiting_download(result.name) is not None
    assert "A copy is ready to download" in result.detail


def test_any_listed_backup_downloads_with_its_checksum(live, factory, configured, super_admin_client, db):
    result = runner.run_backup(factory, None, NOW, sources=live)
    resp = super_admin_client.get(f"/api/system/backups/archives/{result.name}/download")
    assert resp.status_code == 200 and resp.content == (configured / result.name).read_bytes()
    assert resp.headers["X-Checksum-SHA256"] == result.sha256
    assert (configured / result.name).is_file()  # the location's copy stays
    unknown = archive_name(NOW + timedelta(days=1))
    (configured / unknown).write_bytes(b"no record of this one")
    resp = super_admin_client.get(f"/api/system/backups/archives/{unknown}/download")
    assert resp.headers["X-Checksum-SHA256"] == hashlib.sha256(b"no record of this one").hexdigest()
    gone = super_admin_client.get(f"/api/system/backups/archives/{archive_name(NOW + timedelta(days=2))}/download")
    assert gone.status_code == 404


def test_a_backup_in_a_bucket_is_fetched_sent_and_removed(live, factory, recipient, super_admin_client, db,
                                                          monkeypatch):
    from moto import mock_aws

    from backend.services.backup import options

    with mock_aws():
        import boto3

        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="keevah-backups")
        location = {"kind": "s3", "bucket": "keevah-backups", "prefix": "", "region": "us-east-1",
                    "endpoint": "", "access_key_id": "test", "secret_access_key_enc": encrypt_value("test")}
        db.merge(SystemSetting(key=options.KEY, value={"location": location, "age_recipient": recipient,
                                                       "keep": {"by": "count", "count": 5}, "schedule": {},
                                                       "notify": {"to": [], "failures_only": True}}))
        db.commit()
        result = runner.run_backup(factory, None, NOW, sources=live)
        assert result.ok, result.detail
        resp = super_admin_client.get(f"/api/system/backups/archives/{result.name}/download")
        assert resp.status_code == 200 and resp.headers["X-Checksum-SHA256"] == result.sha256
        assert hashlib.sha256(resp.content).hexdigest() == result.sha256
        assert list(runner.downloads_dir().iterdir()) == []  # the fetched copy went once sent


def test_downloads_not_collected_within_an_hour_are_removed():
    folder = runner.downloads_dir()
    old, new, other = folder / archive_name(NOW), folder / archive_name(NOW + timedelta(1)), folder / "notes.txt"
    for path in (old, new, other):
        path.write_bytes(b"x")
    two_hours_ago = time.time() - 7200
    os.utime(old, (two_hours_ago, two_hours_ago))
    os.utime(other, (two_hours_ago, two_hours_ago))
    runner.remove_expired_downloads()
    assert not old.exists() and new.exists() and other.exists()  # only Keevah's own names


# ------------------------------------------------------------------ starting one: choices, checks, audit


def test_back_up_now_takes_its_choices_and_audits_them(configured, super_admin, super_admin_client, tenant, db,
                                                       monkeypatch):
    asked = []
    monkeypatch.setattr(runner, "requested_backup", lambda user_id, manual=None: asked.append(manual))
    url = "/api/system/backups/run"
    body = {"scope": "organisation", "organisation_id": tenant.id, "destination": "both",
            "label": "  Before changing its set-up ", "keep": True}

    for bad, field in (({"scope": "organisation"}, "organisation_id"),
                       ({"scope": "organisation", "organisation_id": 99999}, "organisation_id"),
                       ({"destination": "download", "keep": True}, "keep"),
                       ({"label": "line\nbreak"}, "label")):
        resp = super_admin_client.post(url, headers=H, json=bad)
        assert resp.status_code == 400 and resp.json()["detail"][0]["loc"] == ["body", field], bad
    assert super_admin_client.post(url, headers=H, json={"label": "x" * 121}).status_code == 422
    assert asked == []

    assert super_admin_client.post(url, headers=H, json=body).status_code == 202
    [choice] = asked
    assert choice.organisation.id == tenant.id and choice.destination == "both" and choice.keep
    assert choice.label == "Before changing its set-up" and choice.user_id == super_admin.id
    [event] = db.scalars(select(AuditEvent).where(AuditEvent.action == "backup.run_requested")).all()
    assert event.details == {"scope": "organisation", "organisation": {"id": tenant.id, "name": tenant.name},
                             "destination": "both", "label": "Before changing its set-up", "keep": True}
    assert super_admin_client.post(url, headers=H).status_code == 429  # still one every 10 minutes


def test_preflight_says_whether_one_can_start_and_if_it_fits(configured, super_admin_client, monkeypatch, live):
    monkeypatch.setattr(archive.Sources, "from_settings", classmethod(lambda cls: live))
    ok = super_admin_client.get("/api/system/backups/preflight").json()
    assert ok["configured"] and not ok["running"] and ok["wait_seconds"] is None and ok["enough"]
    assert ok["estimated_bytes"] > 0 and ok["kept"] == 0 and ok["kept_max"] == runner.KEPT_MAX
    assert [p["enough"] for p in ok["places"]] == [True, True]

    fake_free(monkeypatch, {configured: 1024})
    short = super_admin_client.get("/api/system/backups/preflight").json()
    assert short["enough"] is False and "enough free space in the backup folder" in short["warning"]
    download = super_admin_client.get("/api/system/backups/preflight", params={"destination": "download"}).json()
    assert download["enough"] is True  # the backup folder isn't used
    resp = super_admin_client.post("/api/system/backups/run", headers=H, json={})
    assert resp.status_code == 409 and "enough free space" in resp.json()["detail"]  # refused before it starts

    monkeypatch.setattr(runner, "is_running", lambda: True)
    assert super_admin_client.get("/api/system/backups/preflight").json()["running"] is True


def test_progress_is_shown_while_it_runs_then_cleared(live, factory, folder, recipient, monkeypatch):
    seen = []
    real_encrypt = archive.encrypt

    def watching(path, to):
        with factory() as db:
            seen.append(runner.read_progress(db))
        out = real_encrypt(path, to)
        with factory() as db:
            seen.append(runner.read_progress(db))
        return out

    monkeypatch.setattr(archive, "encrypt", watching)
    result = runner.run_backup(factory, FolderTarget(folder), NOW, sources=live, recipient=recipient,
                               trigger="requested", manual=runner.BackupOptions(label="Nightly test", user_name="Root"))

    assert result.ok
    before, after = seen
    assert before["phase"] == "encrypting" and before["label"] == "Nightly test" and before["by"] == "Root"
    assert before["started_at"] == NOW.isoformat() and before["destination"] == "location"
    assert after["bytes"] == (folder / result.name).stat().st_size  # the sealed file, measured as it's written
    with factory() as db:
        assert runner.read_progress(db) is None and db.get(SystemSetting, runner.PROGRESS_KEY) is None


def test_a_manual_backup_of_one_organisation_never_raises_or_clears_an_outage(two_orgs, tmp_path, recipient,
                                                                             factory, monkeypatch):
    sources, _ids, _alpha = two_orgs
    (tmp_path / "out").mkdir()
    target = FolderTarget(tmp_path / "out")
    reported = []
    monkeypatch.setattr(runner.alerts, "report", reported.append)
    assert runner.run_backup(factory, target, NOW, sources=sources, recipient=recipient).ok
    gone = archive.Organisation(99999, "Gone", "gone")
    failed = runner.run_backup(factory, target, NOW + timedelta(hours=1), sources=sources, recipient=recipient,
                               manual=org_options(gone))

    assert not failed.ok and "isn't in the database" in failed.detail
    assert len(reported) == 1  # only the whole-server run
    with factory() as db:
        status = runner.read_status(db)
    assert status["ok"] is False and status["last_success_at"] == NOW.isoformat()
    assert runner.health(status, NOW + timedelta(hours=2), True).ok  # the outage alerts still see a good backup


def test_emails_name_the_label_and_who_started_it(live, factory, folder, recipient, monkeypatch):
    from backend.services import notifications

    notices = []
    monkeypatch.setattr(notifications, "notify_operators", lambda db, notice: notices.append(notice) or [])
    with factory() as db:
        db.merge(SystemSetting(key="backup_settings", value={
            "location": {"kind": "folder", "path": str(folder)}, "age_recipient": recipient,
            "keep": {"by": "count", "count": 5}, "schedule": {}, "notify": {"to": [], "failures_only": False}}))
        db.commit()

    assert runner.run_backup(factory, None, NOW, sources=live, trigger="requested",
                             manual=runner.BackupOptions(label="Before the upgrade", user_name="Rana")).ok

    [notice] = notices
    assert notice.subject == "Keevah backup finished"
    assert "Started by Rana with Back up now." in notice.lines and "Label: Before the upgrade" in notice.lines
    assert notice.lines[0].startswith("The manual backup of everything at")


def test_back_up_now_without_a_body_still_backs_up_everything(configured, super_admin_client, monkeypatch):
    asked = []
    monkeypatch.setattr(runner, "requested_backup", lambda user_id, manual=None: asked.append(manual))
    assert super_admin_client.post("/api/system/backups/run", headers=H).status_code == 202
    [choice] = asked
    assert choice.organisation is None and choice.destination == "location" and not choice.keep


def test_server_identity_is_never_in_an_organisation_backup(two_orgs, tmp_path, recipient, age_identity, factory):
    sources, ids, alpha = two_orgs
    planted = sources.knowledge / str(ids["alpha"]) / archive.NEVER_BACKED_UP[0] / "server-id"
    planted.parent.mkdir(parents=True, exist_ok=True)
    planted.write_bytes(b"server-identity")
    (tmp_path / "out").mkdir()
    result = runner.run_backup(factory, FolderTarget(tmp_path / "out"), NOW, sources=sources, recipient=recipient,
                               manual=org_options(alpha))
    plain, _members, _manifest = unpack(tmp_path / "out" / result.name, age_identity, tmp_path / "u")
    assert b"server-identity" not in plain
