import logging

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

REQUIRED = {
    "GEMINI_API_KEY": "test-key",
    "JWT_SECRET_KEY": "a" * 32,
    "DB_ENCRYPT_KEY": Fernet.generate_key().decode(),
    "INTERNAL_API_SECRET": "internal-secret-0123",
}


def _set_env(monkeypatch, **overrides):
    for key, value in {**REQUIRED, **overrides}.items():
        monkeypatch.setenv(key, value)


def test_settings_loads_required_fields(monkeypatch):
    _set_env(monkeypatch)
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    from backend.config import Settings

    s = Settings(_env_file=None)
    assert s.gemini_api_key == "test-key"
    assert s.environment == "development"
    # Models a new install can use today; the old gemini-2.0 defaults are retired (verified 2026-10-23).
    assert s.gemini_live_model == "gemini-3.8-live"
    assert s.gemini_summary_model == "gemini-3.5-flash"
    assert s.gemini_summary_fallback_model == "gemini-3.1-flash-lite"  # used when the main one is busy
    assert s.is_production is False


def test_settings_rejects_short_jwt_secret(monkeypatch):
    _set_env(monkeypatch, JWT_SECRET_KEY="too-short")
    from backend.config import Settings

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_production_flag(monkeypatch):
    _set_env(monkeypatch, ENVIRONMENT="production")
    from backend.config import Settings

    assert Settings(_env_file=None).is_production is True


# --- Example values copied from .env.example ------------------------------------------------

EXAMPLES = {
    "JWT_SECRET_KEY": "change-me-min-32-chars-random-string-xxxxx",
    "INTERNAL_API_SECRET": "change-me-internal-shared-secret",
    "ASTERISK_AMI_SECRET": "change-me-ami-secret",
    "SUPER_ADMIN_PASSWORD": "ChangeMe!2024Admin",
}


@pytest.mark.parametrize("name", list(EXAMPLES))
def test_production_refuses_to_start_with_an_example_secret(monkeypatch, name):
    _set_env(monkeypatch, ENVIRONMENT="production", **{name: EXAMPLES[name]})
    from backend.config import Settings

    with pytest.raises(ValidationError, match=name):
        Settings(_env_file=None)


def test_development_starts_with_example_secrets_but_warns(monkeypatch, caplog):
    _set_env(monkeypatch, ENVIRONMENT="development", **EXAMPLES)
    from backend.config import Settings

    with caplog.at_level(logging.WARNING, logger="backend.config"):
        Settings(_env_file=None)
    assert "JWT_SECRET_KEY" in caplog.text and "SUPER_ADMIN_PASSWORD" in caplog.text


def test_the_encryption_key_must_be_a_real_fernet_key(monkeypatch):
    _set_env(monkeypatch, DB_ENCRYPT_KEY="change-me-generate-a-fernet-key")
    from backend.config import Settings

    with pytest.raises(ValidationError, match="DB_ENCRYPT_KEY"):
        Settings(_env_file=None)


# --- Secrets never shown (final fix pass B, F1) ----------------------------------------------

def _secret_values() -> dict[str, tuple[str, str]]:
    """Dummy secrets: env name -> (value, the random part a leak would show)."""
    from uuid import uuid4

    parts = {name: uuid4().hex + uuid4().hex for name in (
        "GEMINI_API_KEY", "JWT_SECRET_KEY", "INTERNAL_API_SECRET", "ASTERISK_AMI_SECRET", "SUPER_ADMIN_PASSWORD",
        "SMTP_PASSWORD", "DATABASE_URL")}
    values = {name: (part, part) for name, part in parts.items()}
    values["DATABASE_URL"] = (f"postgresql://keevah:{parts['DATABASE_URL']}@db.example/keevah", parts["DATABASE_URL"])
    fernet = Fernet.generate_key().decode()
    values["DB_ENCRYPT_KEY"] = (fernet, fernet)
    return values


def _shown(text: str, secrets: dict[str, tuple[str, str]]) -> list[str]:
    """The names of the secrets any 8 characters of which appear in the text."""
    return [name for name, (_, part) in secrets.items() if any(part[i:i + 8] in text for i in range(len(part) - 7))]


def _with_secrets(monkeypatch, **overrides) -> dict[str, tuple[str, str]]:
    secrets = _secret_values()
    for name, (value, _) in secrets.items():
        monkeypatch.setenv(name, value)
    for name, value in overrides.items():
        monkeypatch.setenv(name, value)
    return secrets


def test_printed_settings_never_show_a_secret(monkeypatch):
    secrets = _with_secrets(monkeypatch)
    from backend.config import Settings

    s = Settings(_env_file=None)
    assert s.asterisk_ami_secret == secrets["ASTERISK_AMI_SECRET"][0]  # really loaded, only not shown
    assert _shown(repr(s), secrets) == [] and _shown(str(s), secrets) == []
    assert "asterisk_ami_port" in repr(s)  # everything else still shows


@pytest.mark.parametrize("bad", [
    {"ASTERISK_AMI_PORT": "not-a-port"},  # an unrelated field
    {"JWT_SECRET_KEY": "0123456789abcdef-short"},  # a secret that is itself wrong
    {"ENVIRONMENT": "production", "SUPER_ADMIN_PASSWORD": "ChangeMe!2024Admin"},  # a check on the whole settings
])
def test_a_settings_error_never_shows_a_secret(monkeypatch, bad):
    secrets = _with_secrets(monkeypatch, **bad)
    if "JWT_SECRET_KEY" in bad:
        secrets["JWT_SECRET_KEY"] = (bad["JWT_SECRET_KEY"], bad["JWT_SECRET_KEY"])
    if "SUPER_ADMIN_PASSWORD" in bad:
        del secrets["SUPER_ADMIN_PASSWORD"]  # the published example value, not a secret
    from backend.config import Settings

    with pytest.raises(ValidationError) as caught:
        Settings(_env_file=None)
    text = str(caught.value)
    assert _shown(text, secrets) == [] and "input_value" not in text


# --- Tests never read a .env (final fix pass B, F2) ------------------------------------------

def test_the_test_session_never_reads_a_dot_env(tmp_path, monkeypatch):
    from uuid import uuid4

    from backend.config import Settings

    sentinel = uuid4().hex
    (tmp_path / ".env").write_text(f"ASTERISK_AMI_SECRET={sentinel}\nSMTP_PASSWORD={sentinel}\nSMTP_HOST={sentinel}\n")
    monkeypatch.chdir(tmp_path)
    built = Settings()  # the way the app builds its settings, from the working directory's .env
    assert sentinel not in (built.asterisk_ami_secret, built.smtp_password, built.smtp_host)
    assert Settings.model_config["env_file"] is None


def test_lock_file_and_backup_folder_are_anchored_at_the_project_folder(monkeypatch, tmp_path):
    """Like AI_NOTICE_DIR: a relative path is from the Keevah folder, whatever directory a process was started in,
    so every process takes the same lock and backs up to the same folder."""
    from pathlib import Path

    from backend import config

    _set_env(monkeypatch)
    for name in ("SCHEDULER_LOCK_FILE", "BACKUP_DIR"):
        monkeypatch.delenv(name, raising=False)
    root = Path(config.__file__).resolve().parents[1]
    monkeypatch.chdir(tmp_path)

    default = config.Settings(_env_file=None)
    assert default.scheduler_lock_file == str(root / "data" / "scheduler.lock")
    assert default.backup_dir == ""  # still off: an empty folder never becomes the Keevah folder
    relative = config.Settings(_env_file=None, scheduler_lock_file="run/keevah.lock", backup_dir="backups")
    assert relative.scheduler_lock_file == str(root / "run" / "keevah.lock")
    assert relative.backup_dir == str(root / "backups")
    elsewhere = config.Settings(_env_file=None, scheduler_lock_file=str(tmp_path / "s.lock"),
                                backup_dir=str(tmp_path / "nas"))
    assert elsewhere.scheduler_lock_file == str(tmp_path / "s.lock")
    assert elsewhere.backup_dir == str(tmp_path / "nas")
    assert config.Settings(_env_file=None, backup_dir="  ").backup_dir == ""


def test_an_old_whisper_sound_dir_setting_is_ignored(monkeypatch, tmp_path):
    """Warm transfers no longer play a recorded whisper to the colleague: the setting is gone, and an install whose
    .env (or environment) still sets WHISPER_SOUND_DIR starts just as before."""
    from backend.config import Settings

    _set_env(monkeypatch, WHISPER_SOUND_DIR="/var/lib/asterisk/sounds/ai-whisper")
    env_file = tmp_path / "old.env"
    env_file.write_text("WHISPER_SOUND_DIR=/var/lib/asterisk/sounds/ai-whisper\n")
    built = Settings(_env_file=env_file)
    assert "whisper_sound_dir" not in Settings.model_fields and not hasattr(built, "whisper_sound_dir")


def test_the_log_folder_is_anchored_at_the_project_folder(monkeypatch, tmp_path):
    """LOG_DIR holds the telephony log and the call records it couldn't deliver. The packaged app points it into its
    data folder, since its Keevah folder is the read-only bundle; a relative path is from the Keevah folder."""
    from pathlib import Path

    from backend import config

    _set_env(monkeypatch)
    monkeypatch.delenv("LOG_DIR", raising=False)
    root = Path(config.__file__).resolve().parents[1]
    monkeypatch.chdir(tmp_path)

    assert config.Settings(_env_file=None).log_dir == str(root / "logs")
    assert config.Settings(_env_file=None, log_dir="var/log").log_dir == str(root / "var" / "log")
    assert config.Settings(_env_file=None, log_dir=str(tmp_path / "logs")).log_dir == str(tmp_path / "logs")


@pytest.mark.parametrize("value, expected", [(None, True), ("1", True), ("0", False), ("false", False)])
def test_calm_vad_switch_is_on_unless_turned_off(monkeypatch, value, expected):
    _set_env(monkeypatch)
    monkeypatch.delenv("KEEVAH_CALM_VAD", raising=False)
    if value is not None:
        monkeypatch.setenv("KEEVAH_CALM_VAD", value)
    from backend.config import Settings

    assert Settings(_env_file=None).calm_vad is expected
