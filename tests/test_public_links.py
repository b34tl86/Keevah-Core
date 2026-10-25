from backend.config import settings
from backend.services.public_links import public_url


def test_public_url_joins_and_none_when_unset(monkeypatch):
    monkeypatch.setattr(settings, "public_base_url", "")
    assert public_url("/call-logs/5") is None
    monkeypatch.setattr(settings, "public_base_url", "https://app.keevah.ae")
    assert public_url("/call-logs/5") == "https://app.keevah.ae/call-logs/5"
    monkeypatch.setattr(settings, "public_base_url", "https://app.keevah.ae/")
    assert public_url("/call-logs/5") == "https://app.keevah.ae/call-logs/5"
    assert public_url("call-logs/5") == "https://app.keevah.ae/call-logs/5"
