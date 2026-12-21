"""A call from a saved contact shows the contact's name in Call logs, not "Unknown caller"."""
from sqlalchemy import select

from backend.models import CallerOptOut, CallLog, Contact
from backend.services import caller_data
from tests.conftest import make_call_log, make_tenant
from tests.test_internal_router import SECRET, UUID, _ingest_payload

NUMBER = "+971501234567"


def _contact(db, tenant, name="Ahmed at Emaar", number=NUMBER, **extra):
    db.add(Contact(tenant_id=tenant.id, name=name, number=number, **extra))
    db.commit()


def _ingest(client, tenant, **overrides):
    return client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", headers=SECRET,
                       json=_ingest_payload(**{"caller_id": "050 123 4567", "caller_name": None, **overrides}))


def test_a_new_call_from_a_contact_is_stored_under_the_contacts_name(client, db, tenant):
    _contact(db, tenant)
    assert _ingest(client, tenant).status_code == 201
    assert db.scalar(select(CallLog)).caller_name == "Ahmed at Emaar"


def test_a_name_the_caller_gave_wins(client, db, tenant):
    _contact(db, tenant)
    _ingest(client, tenant, caller_name="Ahmed K")
    assert db.scalar(select(CallLog)).caller_name == "Ahmed K"


def test_a_stranger_stays_unnamed(client, db, tenant):
    _ingest(client, tenant)
    assert db.scalar(select(CallLog)).caller_name is None


def test_a_contact_saved_with_only_a_number_gives_no_name(client, db, tenant):
    _contact(db, tenant, name="050 123 4567")
    _ingest(client, tenant)
    assert db.scalar(select(CallLog)).caller_name is None


def test_the_list_and_the_detail_name_an_older_unnamed_call(admin_client, db, tenant):
    _contact(db, tenant)
    log = make_call_log(db, tenant, caller_id="050 123 4567", caller_name=None, caller_e164=NUMBER)
    other = make_call_log(db, tenant, caller_id="+15550009999", caller_name=None, caller_e164="+15550009999")
    named = make_call_log(db, tenant, caller_name="Given", caller_e164=NUMBER)
    rows = {r["id"]: r["caller_name"] for r in admin_client.get("/api/call-logs").json()["items"]}
    assert rows == {log.id: "Ahmed at Emaar", other.id: None, named.id: "Given"}
    assert admin_client.get(f"/api/call-logs/{log.id}").json()["caller_name"] == "Ahmed at Emaar"
    assert db.get(CallLog, log.id).caller_name is None  # shown, not rewritten


def test_a_merged_number_is_found_too(admin_client, db, tenant):
    _contact(db, tenant, number="+971509998888", other_numbers=[NUMBER])
    log = make_call_log(db, tenant, caller_name=None, caller_e164=NUMBER)
    assert admin_client.get(f"/api/call-logs/{log.id}").json()["caller_name"] == "Ahmed at Emaar"


def test_a_caller_who_opted_out_is_never_named(admin_client, db, tenant):
    _contact(db, tenant)
    db.add(CallerOptOut(tenant_id=tenant.id, number_hash=caller_data.opt_out_hash(tenant.id, NUMBER)))
    db.commit()
    log = make_call_log(db, tenant, caller_name=None, caller_e164=NUMBER)
    assert admin_client.get(f"/api/call-logs/{log.id}").json()["caller_name"] is None


def test_another_organisations_contact_is_not_used(admin_client, db, tenant):
    _contact(db, make_tenant(db, "Other Co", "other"))
    log = make_call_log(db, tenant, caller_name=None, caller_e164=NUMBER)
    assert admin_client.get(f"/api/call-logs/{log.id}").json()["caller_name"] is None


def test_the_list_and_the_detail_carry_the_contacts_company(admin_client, db, tenant):
    _contact(db, tenant, company="Emaar")
    named = make_call_log(db, tenant, caller_name="Given", caller_company="Own Co", caller_e164=NUMBER)
    other = make_call_log(db, tenant, caller_name=None, caller_e164="+15550009999")
    rows = {r["id"]: r for r in admin_client.get("/api/call-logs").json()["items"]}
    assert rows[named.id]["contact_company"] == "Emaar"  # the call's own company stays in caller_company
    assert rows[named.id]["caller_company"] == "Own Co"
    assert rows[other.id]["contact_company"] is None
    assert admin_client.get(f"/api/call-logs/{named.id}").json()["contact_company"] == "Emaar"


def test_a_contact_without_a_company_gives_none(admin_client, db, tenant):
    _contact(db, tenant)
    log = make_call_log(db, tenant, caller_name=None, caller_e164=NUMBER)
    assert admin_client.get(f"/api/call-logs/{log.id}").json()["contact_company"] is None


def test_a_caller_who_opted_out_gets_no_company(admin_client, db, tenant):
    _contact(db, tenant, company="Emaar")
    db.add(CallerOptOut(tenant_id=tenant.id, number_hash=caller_data.opt_out_hash(tenant.id, NUMBER)))
    db.commit()
    log = make_call_log(db, tenant, caller_name=None, caller_e164=NUMBER)
    assert admin_client.get(f"/api/call-logs/{log.id}").json()["contact_company"] is None
    assert admin_client.get("/api/call-logs").json()["items"][0]["contact_company"] is None
