"""UAE numbers staff may dial out to, and how they're dialled."""
import pytest

from backend.services.phone_numbers import dial_string, national, uae_number


@pytest.mark.parametrize(("text", "e164"), [
    ("050 123 4567", "+971501234567"),
    ("0501234567", "+971501234567"),
    ("+971 50-123-4567", "+971501234567"),
    ("00971501234567", "+971501234567"),
    ("(055) 987 6543", "+971559876543"),
    ("04 234 5678", "+97142345678"),
    ("+971 2 234 5678", "+97122345678"),
    ("09 223 4567", "+97192234567"),
])
def test_uae_mobiles_and_landlines(text, e164):
    assert uae_number(text) == e164


@pytest.mark.parametrize("text", [
    "", "   ", "999", "112", "0999", "+971999",  # emergency and short
    "0900 123 456", "+971 900 12345", "09001234567",  # premium
    "800 4444", "0800 12345",  # free-phone service numbers aren't a mobile or landline
    "+44 20 7946 0958", "0044207946 0958", "+966 50 123 4567",  # international
    "050 123 456", "050 123 45678",  # too short, too long
    "0501234567 ext 2", "call me", "05O1234567",  # not a number
    "0050123456",
])
def test_everything_else_is_refused(text):
    assert uae_number(text) is None


def test_the_dial_string_is_the_prefix_then_the_national_number():
    assert dial_string("+971501234567", "") == "0501234567"
    assert dial_string("+97142345678", "9") == "904 2345678".replace(" ", "")
    assert national("+971501234567") == "050 123 4567"
    assert national("+97142345678") == "04 234 5678"
