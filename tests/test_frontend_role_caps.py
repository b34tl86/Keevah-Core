"""The dashboard's tests build people from frontend/src/lib/role-caps.json. Keep it equal to the backend's table."""
import json
from pathlib import Path

from backend.permissions import ROLE_CAPS

ROLE_CAPS_JSON = Path(__file__).resolve().parent.parent / "frontend" / "src" / "lib" / "role-caps.json"


def test_frontend_role_caps_match_the_backend():
    data = json.loads(ROLE_CAPS_JSON.read_text())
    assert data == {role.value: sorted(c.value for c in caps) for role, caps in ROLE_CAPS.items()}
