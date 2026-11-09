"""Security notices by email, and errors that name the form field they belong to."""
from fastapi.testclient import TestClient

from tests.conftest import DEFAULT_PASSWORD, enrol_two_step, login, totp_code

H = {"X-CSRF-Token": "test-csrf-token"}
NEW_PASSWORD = "N3w!Passw0rd-2026"


def _subjects(outbox, to):
    return [m["subject"] for m in outbox if m["to"] == to]


# ------------------------------------------------------------------ notices

def test_changing_your_password_sends_a_notice(admin_client, admin, mail_server):
    body = {"current_password": DEFAULT_PASSWORD, "new_password": NEW_PASSWORD}
    assert admin_client.post("/auth/password", json=body, headers=H).status_code == 200
    assert _subjects(mail_server, admin.email) == ["Your Keevah password was changed"]


def test_turning_two_step_on_and_making_new_codes_send_notices(app, admin, mail_server):
    from tests.conftest import csrf_headers

    desk = TestClient(app)
    login(desk, admin.email)
    secret = desk.post("/auth/two-step/setup", json={"current_password": DEFAULT_PASSWORD},
                       headers=csrf_headers(desk)).json()["secret"]
    desk.post("/auth/two-step/enable", json={"code": totp_code(secret)}, headers=csrf_headers(desk))
    body = {"current_password": DEFAULT_PASSWORD, "code": totp_code(secret, 1)}
    assert desk.post("/auth/two-step/recovery-codes", json=body, headers=csrf_headers(desk)).status_code == 200
    assert _subjects(mail_server, admin.email) == ["Two-step sign-in is on for your Keevah account",
                                                   "New recovery codes for your Keevah account"]


def test_turning_two_step_off_sends_a_notice(admin_client, db, admin, mail_server):
    secret = enrol_two_step(db, admin)
    body = {"current_password": DEFAULT_PASSWORD, "code": totp_code(secret)}
    assert admin_client.post("/auth/two-step/disable", json=body, headers=H).status_code == 200
    assert _subjects(mail_server, admin.email) == ["Two-step sign-in is off for your Keevah account"]


def test_an_admins_changes_are_told_to_the_person(admin_client, db, viewer, mail_server):
    enrol_two_step(db, viewer)
    admin_client.post(f"/api/tenants/{viewer.tenant_id}/members/{viewer.id}/two-step/reset", headers=H)
    admin_client.put(f"/api/tenants/{viewer.tenant_id}/members/{viewer.id}/account", json={"password": NEW_PASSWORD}, headers=H)
    admin_client.put(f"/api/tenants/{viewer.tenant_id}/members/{viewer.id}/account", json={"email": "desk@test.com"}, headers=H)
    assert _subjects(mail_server, "viewer@test.com") == ["Your Keevah two-step sign-in was reset",
                                                         "Your Keevah password was reset",
                                                         "Your Keevah email address was changed"]


def test_the_server_command_tells_the_person(db, viewer, mail_server):
    from scripts.reset_two_step import reset

    enrol_two_step(db, viewer)
    reset(db, viewer.email)
    assert _subjects(mail_server, viewer.email) == ["Your Keevah two-step sign-in was reset"]


def test_setting_two_step_up_at_sign_in_sends_a_notice(app, db, admin, mail_server):
    from tests.conftest import csrf_headers
    from tests.test_two_step_login import _require_two_step

    _require_two_step(db)
    desk = TestClient(app)
    login(desk, admin.email)
    secret = desk.post("/auth/login/enrol/start", headers=csrf_headers(desk)).json()["secret"]
    desk.post("/auth/login/enrol/confirm", json={"code": totp_code(secret)}, headers=csrf_headers(desk))
    assert _subjects(mail_server, admin.email) == ["Two-step sign-in is on for your Keevah account"]


def test_no_email_server_means_no_notices_and_no_errors(admin_client, no_mail_server):
    body = {"current_password": DEFAULT_PASSWORD, "new_password": NEW_PASSWORD}
    assert admin_client.post("/auth/password", json=body, headers=H).status_code == 200


# ------------------------------------------------------------------ errors name their field

def _loc(resp):
    return resp.json()["detail"][0]["loc"]


def test_a_wrong_current_password_is_an_error_on_that_field(admin_client):
    body = {"current_password": "Wrong!Pass123", "new_password": NEW_PASSWORD}
    resp = admin_client.post("/auth/password", json=body, headers=H)
    assert resp.status_code == 400 and _loc(resp) == ["body", "current_password"]
    resp = admin_client.post("/auth/email/request", json={"new_email": "x@test.com", "current_password": "Wrong!1aA"},
                             headers=H)
    assert resp.status_code == 400 and _loc(resp) == ["body", "current_password"]


def test_a_wrong_code_is_an_error_on_the_code_field(admin_client, db, admin):
    enrol_two_step(db, admin)
    body = {"current_password": DEFAULT_PASSWORD, "code": "000000"}
    resp = admin_client.post("/auth/two-step/disable", json=body, headers=H)
    assert resp.status_code == 400 and _loc(resp) == ["body", "code"]


def test_your_own_address_and_a_taken_one_are_errors_on_the_email_field(admin_client, admin, viewer, no_mail_server):
    same = admin_client.post("/auth/email/request", json={"new_email": admin.email, "current_password": DEFAULT_PASSWORD},
                             headers=H)
    assert same.status_code == 400 and _loc(same) == ["body", "new_email"]
    taken = admin_client.post("/auth/email/request",
                              json={"new_email": viewer.email, "current_password": DEFAULT_PASSWORD}, headers=H)
    assert taken.status_code == 409 and _loc(taken) == ["body", "new_email"]
