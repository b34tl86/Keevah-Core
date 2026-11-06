"""The setup checklist: required and optional items, each done only when the thing it names is really in place."""
import pytest

from backend.models import AuditEvent, TestCall
from backend.services import setup_checklist
from tests.conftest import make_call_log, make_tenant

KEYS = ["wiring", "pbx", "receptionist", "departments", "email", "test_call", "hours", "knowledge"]
REQUIRED = KEYS[:6]
LINKS = {
    "wiring": "/settings/phone-system#pbx", "pbx": "/settings/phone-system#pbx",
    "receptionist": "/settings/receptionist#receptionist", "departments": "/settings/departments#departments",
    "email": "/settings/email-summaries#notifications", "test_call": "/settings/setup#test-call",
    "hours": "/settings/hours#hours", "knowledge": "/settings/knowledge",
}


@pytest.fixture(autouse=True)
def no_email_server(no_mail_server):
    return no_mail_server


def items(db, tenant):
    db.refresh(tenant)
    return {i.key: i for i in setup_checklist.build(db, tenant).items}


def pbx_test(db, tenant, outcome="success", **kw):
    db.add(AuditEvent(action="tenant.pbx_tested", outcome=outcome, tenant_id=tenant.id, details={}, **kw))
    db.commit()


def blank(db, tenant):
    tenant.receptionist_name, tenant.ai_voice, tenant.department_extensions = None, "", {}
    db.commit()


def test_new_org_has_nothing_done(db, tenant):
    blank(db, tenant)
    setup = setup_checklist.build(db, tenant)
    assert [i.key for i in setup.items] == KEYS
    assert [i.required for i in setup.items] == [True] * 6 + [False] * 2
    assert {i.key: i.link for i in setup.items} == LINKS
    assert not any(i.done for i in setup.items)
    assert (setup.required_done, setup.required_total) == (0, 6)


def make_wired(db, tenant):
    tenant.asterisk_trunk, tenant.asterisk_context = "acme-pbx", "from-acme"


def make_receptionist(db, tenant):
    tenant.receptionist_name, tenant.ai_voice = "Sam", "Aoede"


def make_departments(db, tenant):
    tenant.department_extensions = {"sales": "101"}


def make_email(db, tenant):
    tenant.notification_email = "boss@example.com"


def make_hours(db, tenant):
    tenant.opening_hours = {"mon": [["09:00", "17:00"]]}


def make_pbx(db, tenant):
    pbx_test(db, tenant)


def make_test_call(db, tenant):
    db.add(TestCall(tenant_id=tenant.id, target="+971500000000", status="finished"))


def make_knowledge(db, tenant, monkeypatch):
    monkeypatch.setattr(setup_checklist, "has_knowledge", lambda _db, tid: tid == tenant.id)


@pytest.mark.parametrize("key,make", [
    ("wiring", make_wired), ("pbx", make_pbx), ("receptionist", make_receptionist),
    ("departments", make_departments), ("test_call", make_test_call), ("hours", make_hours),
])
def test_each_item_turns_done(db, tenant, key, make):
    blank(db, tenant)
    make(db, tenant)
    db.commit()
    result = items(db, tenant)
    assert result[key].done
    assert [k for k, i in result.items() if i.done] == [key]


def test_knowledge_turns_done(db, tenant, monkeypatch):
    blank(db, tenant)
    make_knowledge(db, tenant, monkeypatch)
    assert [k for k, i in items(db, tenant).items() if i.done] == ["knowledge"]


def test_email_needs_recipient_and_server(db, tenant, monkeypatch):
    blank(db, tenant)
    tenant.notification_email = "boss@example.com"
    db.commit()
    assert not items(db, tenant)["email"].done  # recipient, but no email server
    monkeypatch.setattr(setup_checklist, "resolve_smtp_config", lambda _db, _t=None: object())
    assert items(db, tenant)["email"].done
    tenant.notification_email = None
    db.commit()
    assert not items(db, tenant)["email"].done  # server, but no recipient


@pytest.mark.parametrize("name,voice", [("Sam", ""), (None, "Aoede"), ("  ", "Aoede")])
def test_receptionist_needs_name_and_voice(db, tenant, name, voice):
    tenant.receptionist_name, tenant.ai_voice = name, voice
    db.commit()
    assert not items(db, tenant)["receptionist"].done


def test_wiring_needs_both_fields(db, tenant):
    tenant.asterisk_trunk, tenant.asterisk_context = "acme-pbx", None
    db.commit()
    assert not items(db, tenant)["wiring"].done


def test_test_call_must_have_finished(db, tenant):
    db.add(TestCall(tenant_id=tenant.id, target="+971500000000", status="no_answer"))
    db.commit()
    assert not items(db, tenant)["test_call"].done


def test_other_orgs_progress_does_not_count(db, tenant):
    blank(db, tenant)
    other = make_tenant(db, "Other", "other")
    pbx_test(db, other)
    db.add(TestCall(tenant_id=other.id, target="+971500000000", status="finished"))
    db.commit()
    result = items(db, tenant)
    assert not result["pbx"].done and not result["test_call"].done


def test_failed_latest_pbx_test_not_done(db, tenant):
    pbx_test(db, tenant, "success")
    assert items(db, tenant)["pbx"].done
    pbx_test(db, tenant, "failure")
    result = items(db, tenant)["pbx"]
    assert not result.done and result.detail
    pbx_test(db, tenant, "success")
    assert items(db, tenant)["pbx"].done


def test_optional_items_not_counted(db, tenant, monkeypatch):
    blank(db, tenant)
    make_hours(db, tenant)
    make_knowledge(db, tenant, monkeypatch)
    db.commit()
    setup = setup_checklist.build(db, tenant)
    assert (setup.required_done, setup.required_total) == (0, 6)


def test_required_count_follows_required_items(db, tenant):
    blank(db, tenant)
    make_wired(db, tenant)
    make_pbx(db, tenant)
    db.commit()
    setup = setup_checklist.build(db, tenant)
    assert (setup.required_done, setup.required_total) == (2, 6)


def test_setup_route_shape(admin_client, tenant):
    body = admin_client.get(f"/api/tenants/{tenant.id}/setup").json()
    assert set(body) == {"items", "required_done", "required_total"}
    assert set(body["items"][0]) == {"key", "label", "done", "required", "link", "detail"}
    assert [i["key"] for i in body["items"]] == KEYS


def test_super_admin_reads_any_org(super_admin_client, tenant):
    assert super_admin_client.get(f"/api/tenants/{tenant.id}/setup").status_code == 200


def test_setup_viewer_forbidden_and_other_org_404(viewer_client, admin_client, db, tenant):
    assert viewer_client.get(f"/api/tenants/{tenant.id}/setup").status_code == 403
    other = make_tenant(db, "Other", "other")
    assert admin_client.get(f"/api/tenants/{other.id}/setup").status_code == 404


def test_setup_requires_sign_in(client, tenant):
    assert client.get(f"/api/tenants/{tenant.id}/setup").status_code == 401


def test_call_logs_say_whether_a_call_was_a_test(admin_client, db, tenant):
    ordinary = make_call_log(db, tenant)
    test = make_call_log(db, tenant, is_test=True)
    body = admin_client.get("/api/call-logs").json()["items"]
    assert {i["id"]: i["is_test"] for i in body} == {ordinary.id: False, test.id: True}
    assert admin_client.get(f"/api/call-logs/{test.id}").json()["is_test"] is True
