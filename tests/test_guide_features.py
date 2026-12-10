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
        assert {"id", "icon", "tone", "title", "text", "linkLabel", "to"} <= set(feat) <= {
            "id", "icon", "tone", "title", "text", "linkLabel", "to", "cap"}


def test_every_cap_is_a_real_capability():
    real = {c.value for c in Cap}
    for item in _items():
        cap = item.get("cap")
        caps = [] if cap is None else [cap] if isinstance(cap, str) else cap
        assert cap is None or caps, item["id"]
        assert set(caps) <= real, item["id"]


def test_every_to_is_an_app_path():
    for item in _items():
        assert re.fullmatch(r"/\S*", item["to"]), item["id"]
