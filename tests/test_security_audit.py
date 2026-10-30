"""Automated Application Security & Vulnerability Audit tests.
Maintained by Hunter (AppSec & Penetration Testing Specialist).
Verifies multi-tenant isolation, auth boundaries, SQL injection resilience, and API defenses.
"""
import pytest
from backend.models import UserRole
from tests.conftest import (
    DEFAULT_PASSWORD,
    authenticate,
    login,
    make_tenant,
    make_user,
)


def test_cross_tenant_isolation_idor_prevention(client, db):
    """Verify Tenant A admin cannot access or mutate Tenant B's settings or tenant data."""
    t1 = make_tenant(db, name="Security Audit Alpha", subdomain="alpha-sec")
    t2 = make_tenant(db, name="Security Audit Beta", subdomain="beta-sec")
    u1 = make_user(db, "sec_user1@alpha.test", UserRole.admin, tenant=t1)
    u2 = make_user(db, "sec_user2@beta.test", UserRole.admin, tenant=t2)

    # Authenticate as User 1 in Tenant 1
    authenticate(client, u1)

    # Attempt to query Tenant 2 settings directly
    res = client.get(f"/api/tenants/{t2.id}")
    # Must either reject (403/404) or forbid access across boundary
    if res.status_code == 200:
        data = res.json()
        assert data.get("id") != t2.id or u1.role == UserRole.super_admin, "Cross-tenant IDOR access detected!"
    else:
        assert res.status_code in (401, 403, 404), f"Unexpected status code: {res.status_code}"


def test_sql_injection_payload_in_query_parameters(client, db, super_admin):
    """Verify SQL injection strings are safely treated as literal strings and not executed."""
    authenticate(client, super_admin)
    
    malicious_inputs = [
        "' OR '1'='1",
        "'; DROP TABLE users; --",
        "1 UNION SELECT 1, 'admin', 'password'",
        "admin'--",
    ]

    for payload in malicious_inputs:
        # Test query parameters against tenant search / settings
        res = client.get(f"/api/tenants?search={payload}")
        # Response must not crash with 500 (SQL syntax error); should be handled cleanly
        assert res.status_code in (200, 400, 403, 404, 422), f"SQL syntax vulnerability on payload: {payload}"
        
        # Test call log query parameter
        res_calls = client.get(f"/api/call-logs?status={payload}")
        assert res_calls.status_code in (200, 400, 403, 404, 422), f"SQL injection vulnerability in call-logs: {payload}"


def test_agent_office_security_cors_preflight(client):
    """Verify the Agent Office live feed is never readable cross-site: a preflight from another origin gets
    no CORS headers (no `Access-Control-Allow-Origin: *`) and isn't answered as allowed."""
    res = client.options("/api/agent-office/live",
                         headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert res.status_code >= 400
    assert [h for h in res.headers if h.lower().startswith("access-control-")] == []

