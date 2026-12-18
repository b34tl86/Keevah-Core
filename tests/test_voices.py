"""Voice picker: the catalogue, and previews that really use the chosen voice."""
import pytest

from backend.services import voice_service

H = {"X-CSRF-Token": "test-csrf-token"}


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(voice_service, "CACHE_DIR", tmp_path)


@pytest.fixture
def synth(monkeypatch):
    calls: list[str] = []

    async def fake(voice: str, model: str) -> bytes:
        calls.append(voice)
        return b"\x10\x00" * 2400

    monkeypatch.setattr(voice_service, "_synthesize", fake)
    return calls


def test_thirteen_voices_with_googles_descriptions(admin_client):
    voices = {v["id"]: v for v in admin_client.get("/api/voices").json()}
    assert len(voices) == 13
    assert sorted(v["gender"] for v in voices.values()) == ["Female"] * 6 + ["Male"] * 6 + ["Not stated"]
    assert voices["Kore"]["tone"] == "Firm" and voices["Fenrir"]["tone"] == "Excitable"
    assert voices["Charon"]["tone"] == "Informative" and voices["Sulafat"]["tone"] == "Warm"
    assert (voices["Daro"]["tone"], voices["Hali"]["tone"], voices["Fola"]["tone"]) == ("Confident", "Calm", "Friendly")


def test_a_preview_is_spoken_in_the_chosen_voice_and_cached(admin_client, synth):
    first = admin_client.get("/api/voices/Charon/preview")
    assert first.status_code == 200 and first.headers["content-type"] == "audio/wav"
    assert admin_client.get("/api/voices/Charon/preview").content == first.content
    admin_client.get("/api/voices/Kore/preview")
    assert synth == ["Charon", "Kore"]  # one synthesis per voice, in that voice


def test_previews_are_private_to_the_signed_in_user(admin_client, synth):
    cache = admin_client.get("/api/voices/Aoede/preview").headers["cache-control"]
    assert "private" in cache and "public" not in cache


def test_when_gemini_fails_the_preview_says_so_and_nothing_wrong_is_cached(admin_client, monkeypatch):
    async def broken(voice: str, model: str) -> bytes:
        raise RuntimeError("503 high demand")

    monkeypatch.setattr(voice_service, "_synthesize", broken)
    assert admin_client.get("/api/voices/Puck/preview").status_code == 503
    assert not list(voice_service.CACHE_DIR.rglob("*.wav"))


def test_only_admins_can_play_previews_and_unknown_voices_are_404(viewer_client, admin_client, synth):
    assert viewer_client.get("/api/voices/Aoede/preview").status_code == 403
    assert admin_client.get("/api/voices/NotAVoice/preview").status_code == 404
    assert synth == []


def test_previews_are_rate_limited(admin_client, synth):
    codes = [admin_client.get("/api/voices/Aoede/preview").status_code for _ in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429


def test_organisations_accept_every_catalogue_voice_and_nothing_else(admin_client, tenant):
    assert admin_client.put(f"/api/tenants/{tenant.id}", json={"ai_voice": "Sulafat"}, headers=H).status_code == 200
    assert admin_client.put(f"/api/tenants/{tenant.id}", json={"ai_voice": "Zephyr"}, headers=H).status_code == 422


def test_an_operator_hears_voice_samples_without_naming_an_organisation(super_admin_client, synth):
    assert super_admin_client.get("/api/voices/Aoede/preview").status_code == 200


def test_a_manager_cannot_hear_voice_samples(manager_client, synth):
    assert manager_client.get("/api/voices/Aoede/preview").status_code == 403


def test_everyone_signed_in_lists_the_voices(staff_client, outsider_client, client):
    assert staff_client.get("/api/voices").status_code == outsider_client.get("/api/voices").status_code == 200
    assert client.get("/api/voices").status_code == 401
