"""Automated tests for Agent Office live telemetry and visualizer endpoints.
"""
from fastapi.testclient import TestClient
from backend.main import create_app
from backend.routers.agent_office import detect_persona_candidate, generate_friendly_name, clean_role_title


def test_agent_office_endpoints():
    app = create_app()
    client = TestClient(app)

    # 1. State / live endpoint
    resp = client.get("/api/agent-office/live")
    assert resp.status_code == 200
    data = resp.json()
    assert "session" in data
    assert "subagents" in data
    assert "metrics" in data

    # 2. HTML visualizer endpoints
    resp_office = client.get("/office")
    assert resp_office.status_code == 200
    assert "text/html" in resp_office.headers["content-type"]
    assert "VibeHQ" in resp_office.text or "canvas" in resp_office.text

    resp_agent_office = client.get("/agent-office")
    assert resp_agent_office.status_code == 200

    resp_viz = client.get("/api/agent-office/visualizer")
    assert resp_viz.status_code == 200


def test_persona_candidate_detection():
    assert detect_persona_candidate("Run vulnerability scan on login") == "Hunter"
    assert detect_persona_candidate("Write fastAPI backend endpoint") == "Felix"
    assert detect_persona_candidate("Refine CSS and Tailwind design tokens") == "Ava"
    assert detect_persona_candidate("Update CHANGELOG.md and docs") == "Archie"
    assert detect_persona_candidate("Run pytest QA test suite") == "Victor"
    assert detect_persona_candidate("Calculate monthly call tally and cdr billing") == "Tally"
    assert detect_persona_candidate("Some generic random task") is None


def test_friendly_name_and_role_cleaning():
    used = set()
    name1 = generate_friendly_name("abc123", "Write unit test suite", used)
    assert name1 == "Victor"
    assert "Victor" in used

    name2 = generate_friendly_name("def456", "Write another test suite", used)
    assert name2 != "Victor"  # Victor was used, so it falls back to a part-timer
    assert name2 in used

    role = clean_role_title("You are implementing Hourly Call Tally")
    assert role == "Hourly Call Tally"
