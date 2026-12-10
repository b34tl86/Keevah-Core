"""The About Keevah page and the help chat share one list of steps and feature cards. The dashboard reads
frontend/src/features/guide/features.json; the server reads backend/guide/features.json. Keep them identical."""
import json
import re
from pathlib import Path

from backend.permissions import Cap

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend" / "src" / "features" / "guide" / "features.json"
BACKEND = ROOT / "backend" / "guide" / "features.json"


def _items():
    data = json.loads(BACKEND.read_text(encoding="utf-8"))
    return data["steps"] + data["features"]


def test_backend_and_frontend_features_are_identical():
    assert json.loads(FRONTEND.read_text(encoding="utf-8")) == json.loads(BACKEND.read_text(encoding="utf-8"))


def test_four_steps_and_nine_features_with_unique_ids():
    data = json.loads(BACKEND.read_text(encoding="utf-8"))
    assert len(data["steps"]) == 4 and len(data["features"]) == 9
    ids = [i["id"] for i in _items()]
    assert len(ids) == len(set(ids))
    for step in data["steps"]:
        assert {"id", "title", "text", "linkLabel", "to"} <= set(step) <= {"id", "title", "text", "linkLabel", "to", "cap"}
    for feat in data["features"]:
        assert {"id", "icon", "title", "text", "linkLabel", "to"} <= set(feat) <= {
            "id", "icon", "title", "text", "linkLabel", "to", "cap"}


def test_every_cap_is_a_real_capability():
    real = {c.value for c in Cap}
    for item in _items():
        cap = item.get("cap")
        caps = [] if cap is None else [cap] if isinstance(cap, str) else cap
        assert cap is None or caps, item["id"]
        assert set(caps) <= real, item["id"]


def test_the_staff_directory_opens_as_its_page_does():
    """The page opens with settings.staff (the list) or settings.sharing (who calls can be emailed to): the card says
    so. The step "Add your people" is about the list, so it needs settings.staff alone."""
    by_id = {i["id"]: i for i in _items()}
    assert by_id["step-staff"]["cap"] == "settings.staff"
    assert by_id["staff-directory"]["cap"] == ["settings.staff", "settings.sharing"]
    assert {i["id"] for i in _items() if i["to"] == "/settings/staff"} == {"step-staff", "staff-directory"}


def test_the_live_calls_card_opens_the_dashboard():
    """"/" is Overview for members and the Group dashboard for super admins: the link names neither."""
    live = next(i for i in _items() if i["id"] == "live-calls")
    assert (live["to"], live["linkLabel"]) == ("/", "Open the dashboard")


def test_every_to_is_an_app_path():
    for item in _items():
        assert re.fullmatch(r"/\S*", item["to"]), item["id"]
