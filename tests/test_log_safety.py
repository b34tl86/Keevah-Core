"""Keys, tokens and passwords never reach the logs (backend/log_safety.py), and release packages hold no source maps
(packaging/check_release_artifact.py)."""
import importlib.util
import io
import logging
import zipfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import log_safety
from backend.log_safety import REDACTED, redact

ROOT = Path(__file__).resolve().parent.parent

GOOGLE = "AIzaSyD" + "x" * 32
SECRETS = {
    "gemini": (f"calling with {GOOGLE} now", GOOGLE),
    "google key query": (f"GET /v1beta/models?key={GOOGLE}", GOOGLE),
    "openai": ("key sk-proj-abcdefghijklmnop1234567890 used", "sk-proj-abcdefghijklmnop1234567890"),
    "anthropic": ("key sk-ant-api03-abcdefghijklmnopqrstuvwxyz used", "sk-ant-api03-abcdefghijklmnopqrstuvwxyz"),
    "github classic": ("token ghp_" + "a1B2" * 9, "ghp_" + "a1B2" * 9),
    "github oauth": ("gho_" + "Z9" * 18 + " expired", "gho_" + "Z9" * 18),
    "github fine-grained": ("github_pat_11ABCDEFG0123456789_abcdefghijklmnopqrstuvwxyz", "github_pat_11ABCDEFG"),
    "bearer": ("Authorization failed for Bearer abc.def-ghi_jkl123", "abc.def-ghi_jkl123"),
    "authorization header": ("headers {'Authorization': 'Basic dXNlcjpwYXNz'}", "dXNlcjpwYXNz"),
    "jwt": ("session eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJlLXZhbHVl ok",
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0"),
    "age": ("AGE-SECRET-KEY-1QQPQZRFR7ZZDN7RJMZRNGYVCQ5SN6E7SXLPCMSQ5N0PDDGKQHGDQ3NQH9N", "AGE-SECRET-KEY-1QQPQ"),
    "aws key id": ("using AKIAIOSFODNN7EXAMPLE for s3", "AKIAIOSFODNN7EXAMPLE"),
    "aws secret": ("aws_secret_access_key=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
                   "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"),
    "password query": ("GET /reset?email=a@b.c&password=hunter22&next=/", "hunter22"),
    "token query": ("GET /auth/invite?token=abcDEF123456 HTTP/1.1", "abcDEF123456"),
    "token fragment": ("link https://keevah.example/invite#token=Zx9-yy_88 sent", "Zx9-yy_88"),
    "api_key form": ("body api_key=s3cr3tvalue&x=1", "s3cr3tvalue"),
    "secret kv": ("client_secret = 'quoted value here'", "quoted value here"),
    "json password": ('{"email": "a@b.c", "password": "Pa\\"ss w0rd!"}', 'Pa\\"ss w0rd!'),
    "json token": ("{'refresh_token': 'r-123456789'}", "r-123456789"),
    "repr password": ("Login(email='a@b.c', password='Hunter2!x')", "Hunter2!x"),
    "smtp password": ("SMTP smtp_password=mailpass99 rejected", "mailpass99"),
    "smtp auth": ("send: 'AUTH PLAIN AGFAYi5jAHBhc3M='", "AGFAYi5jAHBhc3M="),
    "url credentials": ("connecting to postgresql://keevah:dbpass77@db:5432/keevah", "dbpass77"),
    "keevah api token": ("request with kv_0123456789ab_AbCdEfGhIjKlMnOpQrStUvWxYz0123456789-_xyz refused",
                         "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"),
    "keevah webhook secret": ("signing with whsec_Zx9yy88Qq-_abcdefghijklmnop", "Zx9yy88Qq-_abcdefghijklmnop"),
    "private key": ("-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBg\n-----END PRIVATE KEY-----", "MIIEvQIBADANBg"),
}


@pytest.mark.parametrize("text,secret", SECRETS.values(), ids=SECRETS.keys())
def test_each_kind_of_secret_is_redacted(text, secret):
    clean = redact(text)
    assert secret not in clean
    assert REDACTED in clean


def test_what_is_around_a_secret_stays():
    assert redact("GET /reset?email=a@b.c&password=hunter22&next=/") == f"GET /reset?email=a@b.c&password={REDACTED}&next=/"
    assert redact("postgresql://keevah:dbpass77@db/keevah") == f"postgresql://keevah:{REDACTED}@db/keevah"
    assert redact("Bearer abcdefghijkl") == f"Bearer {REDACTED}"


@pytest.mark.parametrize("text", [
    "Password reset email sent to a@b.c",
    "The token expired; asking for a new one",
    "Sent call summary email for call 12 to a@b.c",
    "Organisation 4 left out of Asterisk's configuration: another has its PBX address",
    "max_tokens=1024 token_count=5 sort_key=name",
    "Gemini Live connection closes in 10s; moving the call to a new one",
    "Call 9b1c2d: the caller asked for the receptionist's instructions",
    "Basic information about the caller",
    'GET /api/calls?page=2&size=50 HTTP/1.1" 200',
    "https://keevah.example/dashboard",
    "Skipping sk-1 (too short to be a key)",
])
def test_ordinary_text_is_left_alone(text):
    assert redact(text) == text


@pytest.fixture
def known():
    yield log_safety.remember
    log_safety.forget_all()


def test_known_secret_values_are_redacted_wherever_they_appear(known):
    known("plain-ami-password-77", None, "", "short")
    assert redact("AMI login with plain-ami-password-77 failed") == f"AMI login with {REDACTED} failed"
    assert redact("short words stay short") == "short words stay short"  # under 8 characters: never remembered


def test_configure_remembers_the_secret_settings(known):
    cfg = SimpleNamespace(jwt_secret_key="a-very-long-jwt-secret-value-xyz", smtp_password="mail-secret-99",
                          gemini_api_key="", log_level="")
    root = logging.getLogger()
    level, handlers = root.level, list(root.handlers)
    try:
        log_safety.configure(cfg)
    finally:
        root.setLevel(level)
        root.handlers = handlers
    assert redact("x a-very-long-jwt-secret-value-xyz y mail-secret-99") == f"x {REDACTED} y {REDACTED}"


def test_decrypted_secrets_are_remembered(known):
    from backend.services.crypto import decrypt_secret, encrypt_value

    assert decrypt_secret(encrypt_value("stored-sip-password-1")) == "stored-sip-password-1"
    assert REDACTED in redact("pjsip password stored-sip-password-1")


@contextmanager
def _capture(name: str = "keevah.test", formatter: logging.Formatter | None = None):
    """A logger whose lines go to a string, as the services' handlers would write them; put back afterwards."""
    log_safety.install()
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(formatter or logging.Formatter("%(levelname)s %(message)s"))
    logger = logging.getLogger(name)
    level, propagate = logger.level, logger.propagate
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    try:
        yield logger, stream
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)
        logger.propagate = propagate


def test_the_message_is_redacted_after_its_arguments_are_filled_in():
    with _capture() as (logger, stream):
        logger.info("Calling %s with %s", "https://x/models", f"key={GOOGLE}")
        logger.info("password=%s", "hunter22")
        logger.info("100% done, nothing secret")  # a lone % without arguments stays as it is
    out = stream.getvalue()
    assert GOOGLE not in out and "hunter22" not in out
    assert "INFO Calling https://x/models with key=[REDACTED]" in out
    assert "100% done, nothing secret" in out


def test_exception_tracebacks_are_redacted():
    with _capture() as (logger, stream):
        try:
            raise RuntimeError(f"Gemini refused key {GOOGLE}")
        except RuntimeError:
            logger.exception("Call failed")
    out = stream.getvalue()
    assert "Call failed" in out and "RuntimeError: Gemini refused key [REDACTED]" in out
    assert GOOGLE not in out


def test_records_seen_by_caplog_are_already_clean(caplog):
    log_safety.install()
    with caplog.at_level(logging.INFO, logger="keevah.caplog"):
        logging.getLogger("keevah.caplog").info("token=%s", "abcdef123456")
    assert caplog.records[0].getMessage() == f"token={REDACTED}"


def test_uvicorn_access_lines_keep_their_arguments():
    """Uvicorn's access formatter unpacks the arguments; only the path's secrets go."""
    uvicorn_logging = pytest.importorskip("uvicorn.logging")
    formatter = uvicorn_logging.AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s',
                                                use_colors=False)
    with _capture("uvicorn.access", formatter) as (logger, stream):
        logger.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:5000", "GET", "/auth/x?token=abc123456&page=2", "1.1", 200)
    assert stream.getvalue().startswith(f'127.0.0.1:5000 - "GET /auth/x?token={REDACTED}&page=2 HTTP/1.1" 200')


def test_a_record_that_cant_be_formatted_is_still_logged():
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "%d items", ("not a number",), None)
    log_safety.redact_record(record)  # never raises
    assert record.msg == "%d items"


def test_the_filter_never_drops_a_record():
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "secret=%s", ("abc12345",), None)
    assert log_safety.RedactingFilter().filter(record) is True
    assert record.getMessage() == f"secret={REDACTED}"


# ------------------------------------------------------------------ levels


def test_the_default_level_is_info_and_debug_only_when_asked_for():
    assert log_safety.level_name(SimpleNamespace(log_level="")) == "INFO"
    assert log_safety.level_name(SimpleNamespace(log_level="debug")) == "DEBUG"
    assert log_safety.level_name(SimpleNamespace()) == "INFO"


def test_production_defaults_emit_no_debug_and_keep_noisy_libraries_quiet():
    cfg = SimpleNamespace(environment="production", is_production=True, log_level="")
    root = logging.getLogger()
    level, handlers = root.level, list(root.handlers)
    stream = io.StringIO()
    try:
        log_safety.configure(cfg, handlers=[logging.StreamHandler(stream)])
        logging.getLogger("backend.anything").debug("debug detail")
        logging.getLogger("backend.anything").info("info line")
        logging.getLogger("httpx").info("HTTP Request: POST https://generativelanguage.googleapis.com")
        logging.getLogger("websockets.client").debug("> TEXT '{\"setup\": {\"systemInstruction\": ...}}'")
    finally:
        for handler in root.handlers:
            if handler not in handlers:
                handler.close()
        root.handlers = handlers
        root.setLevel(level)
    out = stream.getvalue()
    assert "info line" in out
    assert "debug detail" not in out and "HTTP Request" not in out and "systemInstruction" not in out


def test_log_level_setting_is_checked():
    from pydantic import ValidationError

    from backend.config import Settings, settings

    assert Settings(**{**settings.model_dump(), "log_level": " debug "}).log_level == "DEBUG"
    with pytest.raises(ValidationError):
        Settings(**{**settings.model_dump(), "log_level": "LOUD"})


# ------------------------------------------------------------------ telephony


def test_a_refused_ingest_never_logs_what_was_sent(caplog):
    import httpx

    from telephony.backend_client import why_refused

    body = {"detail": [{"loc": ["body", "transcripts", 0, "text"], "msg": "String too long",
                        "input": "Caller: my card number is 4111 1111 1111 1111"}]}
    reason = why_refused(httpx.Response(422, json=body))
    assert reason == "body.transcripts.0.text: String too long"
    assert why_refused(httpx.Response(404, json={"detail": "Not found"})) == "Not found"
    assert why_refused(httpx.Response(500, text="<html>Caller said …</html>")) == "28 bytes"


# ------------------------------------------------------------------ release artifacts


def _checker():
    spec = importlib.util.spec_from_file_location("keevah_check_release_artifact",
                                                  ROOT / "packaging" / "check_release_artifact.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = _checker()


def _zip(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return path


CLEAN = {
    "keevah/keevah": b"\x7fELF",
    "keevah/_internal/frontend/dist/index.html": b"<script type=module src=/assets/index.js></script>",
    "keevah/_internal/frontend/dist/assets/index-abc.js": b"console.log(1);",
    "keevah/_internal/frontend/dist/assets/index-abc.css": b"body{}",
    "keevah/_internal/pyproject.toml": b"[project]",
    "keevah/_internal/botocore/data/s3/service-2.json": b"{}",
}


def test_a_clean_package_passes(tmp_path, capsys):
    package = _zip(tmp_path / "keevah-1.0.0-linux.zip", CLEAN)
    assert checker.check(package) == []
    assert checker.main([str(package)]) == 0


@pytest.mark.parametrize("name,data,problem", [
    ("keevah/_internal/frontend/dist/assets/index-abc.js.map", b"{}", "a source map"),
    ("keevah/_internal/frontend/dist/assets/app.js", b"x();\n//# sourceMappingURL=app.js.map", "sourceMappingURL"),
    ("keevah/_internal/frontend/dist/assets/app.css", b"a{}/*# sourceMappingURL=app.css.map */", "sourceMappingURL"),
    ("keevah/_internal/python313.pdb", b"", "debug symbols"),
    ("keevah/_internal/backend/__pycache__/main.cpython-313.pyc", b"", "Python cache"),
    ("keevah/_internal/.env", b"JWT_SECRET_KEY=x", ".env"),
    ("keevah/_internal/.git/config", b"", "git folder"),
    ("keevah/_internal/frontend/node_modules/react/index.js", b"", "node_modules"),
])
def test_a_package_with_debug_or_development_files_fails(tmp_path, capsys, name, data, problem):
    package = _zip(tmp_path / "keevah-1.0.0-linux.zip", {**CLEAN, name: data})
    problems = checker.check(package)
    assert len(problems) == 1 and name in problems[0] and problem in problems[0]
    assert checker.main([str(package)]) == 1
    assert name in capsys.readouterr().err


def test_a_folder_is_checked_too(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html></html>")
    (dist / "assets" / "index.js").write_text("x()")
    assert checker.check(dist) == []
    (dist / "assets" / "index.js.map").write_text("{}")
    assert checker.check(dist) == ["assets/index.js.map: a source map"]


def test_something_that_is_not_a_package_fails(tmp_path):
    other = tmp_path / "notes.txt"
    other.write_text("hello")
    assert checker.main([str(other)]) == 1
    assert checker.main([str(tmp_path / "missing.zip")]) == 1
