"""Telephony switched off on purpose (TELEPHONY_ENABLED=false, as the Mac and Windows packages run) is a known state,
not a fault: the check says so, and the alert engine doesn't watch it."""
import asyncio

from backend.config import Settings, settings
from backend.services import dashboard_status, system_status
from backend.services.alerts import monitors


def _never_connect(monkeypatch):
    async def refuse(*args, **kwargs):
        raise AssertionError("telephony is off on purpose: nothing should be probed")

    monkeypatch.setattr(system_status.asyncio, "open_connection", refuse)


def test_telephony_is_on_by_default():
    assert Settings(_env_file=None).telephony_enabled is True


def test_the_setting_reads_telephony_enabled(monkeypatch):
    monkeypatch.setenv("TELEPHONY_ENABLED", "false")
    assert Settings(_env_file=None).telephony_enabled is False


def test_the_check_says_it_is_off_on_purpose(monkeypatch):
    monkeypatch.setattr(settings, "telephony_enabled", False)
    _never_connect(monkeypatch)
    check = asyncio.run(system_status.check_telephony())
    assert check.name == "telephony" and check.status == "not_configured"
    assert check.detail == "Not started on this computer. Answering live calls needs Linux with Asterisk."


def test_with_it_on_an_unreachable_service_is_still_an_error(monkeypatch):
    monkeypatch.setattr(settings, "telephony_enabled", True)
    monkeypatch.setattr(settings, "fastagi_host", "127.0.0.1")
    monkeypatch.setattr(settings, "fastagi_port", 1)  # nothing listens on port 1
    assert asyncio.run(system_status.check_telephony()).status == "error"


def test_the_alert_engine_does_not_watch_telephony_when_it_is_off(monkeypatch):
    monkeypatch.setattr(settings, "telephony_enabled", False)
    _never_connect(monkeypatch)
    assert asyncio.run(monitors.telephony_observation()) is None


def test_the_alert_engine_still_watches_telephony_when_it_is_on(monkeypatch):
    monkeypatch.setattr(settings, "telephony_enabled", True)
    monkeypatch.setattr(settings, "fastagi_port", 1)
    observation = asyncio.run(monitors.telephony_observation())
    assert observation is not None and observation.ok is False


def test_an_open_telephony_incident_is_forgotten_when_it_is_switched_off(monkeypatch):
    monkeypatch.setattr(settings, "telephony_enabled", False)
    forgotten = []

    class Engine:
        def forget(self, key, tenant_id, why):
            forgotten.append(key)

        def remind(self):
            pass

        def observe(self, observations):
            raise AssertionError("nothing to observe")

    job = next(j for j in monitors.jobs(Engine(), lambda: None) if j.name == "monitor_telephony")
    asyncio.run(job.run())
    assert forgotten == ["telephony"]


def test_the_organisation_panel_shows_it_as_not_set_up(monkeypatch, db, tenant):
    monkeypatch.setattr(settings, "telephony_enabled", False)
    monkeypatch.setattr(dashboard_status, "_asterisk_cached", lambda: _empty())
    panel = asyncio.run(dashboard_status.organisation_status(db, tenant))
    [item] = [i for i in panel.items if i.name == "telephony"]
    assert item.status == "not_configured"


async def _empty():
    return []


def test_the_whisper_folder_is_not_checked_when_telephony_is_off(monkeypatch, tmp_path):
    """Only warm transfers in the telephony service use it, so on Mac and Windows it would be a warning for good, and
    the super admin's pill would always show one thing to look at."""
    monkeypatch.setattr(settings, "telephony_enabled", False)
    monkeypatch.setattr(settings, "whisper_sound_dir", str(tmp_path / "missing" / "ai-whisper"))  # would warn
    check = system_status.check_whisper_dir()
    assert check.name == "whisper_dir" and check.status == "not_configured"
    assert check.detail == "Not used: live calls are off on this computer."


def test_with_telephony_on_the_whisper_folder_is_still_checked(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "telephony_enabled", True)
    monkeypatch.setattr(settings, "whisper_sound_dir", str(tmp_path / "missing" / "ai-whisper"))
    assert system_status.check_whisper_dir().status == "warning"
