"""Lines of the receptionist's instructions that start with // are kept in Settings but never sent to Keeva."""
import pytest

from backend.config import settings
from backend.models import Tenant
from backend.services.instructions import spoken_instructions

SECRET = {"X-Internal-Secret": settings.internal_api_secret}


def test_a_switched_off_line_is_left_out():
    text = 'Greet callers with "Good morning".\n// Mention holiday hours.\nOffer to take a message.'
    assert spoken_instructions(text) == 'Greet callers with "Good morning".\nOffer to take a message.'


@pytest.mark.parametrize("line", ["//off", "   // indented", "\t//tab", "//"])
def test_any_line_starting_with_two_slashes_is_off(line):
    assert spoken_instructions(f"keep\n{line}\nalso keep") == "keep\nalso keep"


@pytest.mark.parametrize("line", ["Visit https://example.com", "Hours: 9//5", "/ one slash", "# A heading"])
def test_slashes_elsewhere_and_headings_stay(line):
    assert spoken_instructions(line) == line


def test_everything_switched_off_leaves_nothing():
    assert spoken_instructions("// a\n  // b") == ""


def test_windows_line_endings_are_handled():
    assert spoken_instructions("one\r\n// two\r\nthree") == "one\nthree"


def test_the_telephony_config_leaves_switched_off_lines_out(client, db, tenant):
    db.get(Tenant, tenant.id).ai_persona_prompt = "You are Acme's receptionist.\n// Say we're closed on Friday.\nBe kind."
    db.commit()
    config = client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()
    assert config["ai_persona_prompt"] == "You are Acme's receptionist.\nBe kind."
    assert "// Say" in db.get(Tenant, tenant.id).ai_persona_prompt  # kept for the dashboard
