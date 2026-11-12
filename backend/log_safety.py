"""Keeps keys, tokens and passwords out of the logs, and sets the log level.

`configure(settings)` runs once at start-up in the backend (backend/main.py) and the telephony service
(telephony/server.py). From then on every log record is cleaned when it is made, before any handler sees it:

- the message, after its %-arguments are filled in, and the traceback of a logged exception;
- known patterns: Google/Gemini keys (AIza…), OpenAI/Anthropic keys (sk-…), GitHub tokens (ghp_…, github_pat_…),
  Keevah API tokens (kv_…) and webhook secrets (whsec_…), "Bearer …", JWTs, age secret keys, AWS access keys, private keys, user:password@ in URLs, "AUTH PLAIN …", and
  password=/secret=/token=/api_key=… in query strings, forms, JSON and Python reprs;
- the exact values of the secret settings (JWT_SECRET_KEY, DB_ENCRYPT_KEY, …), and secrets read from the database
  when they are decrypted (`remember`).

Each match becomes [REDACTED]. Cleaning never stops a record from being logged: if it fails, the record goes out
as it was.

The level is LOG_LEVEL when set, otherwise INFO. Chatty libraries (httpx, websockets, google-genai, …) stay at
WARNING whatever LOG_LEVEL says: at DEBUG they would print request bodies, which hold the AI's instructions.
"""
import logging
import re
import sys
import threading

REDACTED = "[REDACTED]"

# Settings whose exact values are secrets (backend/config.py).
SECRET_SETTINGS = ("gemini_api_key", "jwt_secret_key", "db_encrypt_key", "internal_api_secret", "asterisk_ami_secret",
                   "smtp_password", "super_admin_password", "setup_code")
# Shorter values are left to the patterns: a short password such as "keevah" would hide ordinary words everywhere.
MIN_KNOWN_LENGTH = 8
MAX_KNOWN = 500  # an upper bound, so a bug that remembers values in a loop can't slow every log line down

# These print request and response bodies (the AI's instructions, transcripts) when set to DEBUG.
NOISY_LOGGERS = ("httpx", "httpcore", "websockets", "google_genai", "google.genai", "google.auth", "urllib3",
                 "botocore", "boto3", "s3transfer", "smbprotocol", "smbclient", "multipart", "python_multipart")
UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")
LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"

# A setting or field name that holds a secret: password, db_password, client_secret, csrf_token, api_key, …
# "max_tokens" or "token_count" don't match: the name must end in the word. "key" alone is Google's ?key=.
_NAME = (r"(?:[A-Za-z0-9_.-]*?(?:password|passwd|pwd|passphrase|secret|token|credentials?"
         r"|(?:api|access|secret|private|encrypt|encryption|signing|auth)[_-]?key|apikey)|key)")

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # https://user:password@host: the user stays, the password goes.
    (re.compile(r"(?<=://)([^/\s:@]+):([^/\s@]+)@"), rf"\1:{REDACTED}@"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL), REDACTED),
    (re.compile(r"AGE-SECRET-KEY-1[0-9A-Z]{20,}"), REDACTED),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"), REDACTED),  # Google and Gemini API keys
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), REDACTED),  # OpenAI and Anthropic (sk-ant-…, sk-proj-…)
    (re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"), REDACTED),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), REDACTED),  # AWS access key ids
    (re.compile(r"\bkv_[0-9a-f]{12}_[A-Za-z0-9_-]{8,}"), REDACTED),  # Keevah API tokens (#40)
    (re.compile(r"\bwhsec_[A-Za-z0-9_-]{8,}"), REDACTED),  # Keevah webhook signing secrets (#40)
    (re.compile(r"\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}"), REDACTED),  # JWTs
    (re.compile(r"(?i)\b(authorization[\"']?\s*[:=]\s*[\"']?)(?:(?:bearer|basic|token|digest)\s+)?[^\s\"',;]+"),
     rf"\1{REDACTED}"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}"), rf"\1 {REDACTED}"),
    (re.compile(r"\b(AUTH\s+(?:PLAIN|LOGIN))\s+\S+"), rf"\1 {REDACTED}"),  # SMTP sign-in
    # JSON and Python reprs: "password": "…", 'api_key': '…'
    (re.compile(rf"(?i)([\"']{_NAME}[\"']\s*:\s*)([\"'])(?:\\.|(?!\2)[^\\])*\2"), rf"\1\2{REDACTED}\2"),
    # Query strings, forms, settings and keyword reprs: password=…, ?token=…, api_key='…'
    (re.compile(rf"(?i)\b({_NAME})(\s*=\s*)(?!\[REDACTED\])(\"[^\"]*\"|'[^']*'|[^\s&\"',;)}}\]]+)"),
     rf"\1\2{REDACTED}"),
)

_known: tuple[str, ...] = ()
_known_lock = threading.Lock()
_installed = False


def remember(*values: object) -> None:
    """Redacts these exact values from now on: secrets read from settings or decrypted from the database."""
    global _known
    new = {v.strip() for v in values if isinstance(v, str) and len(v.strip()) >= MIN_KNOWN_LENGTH}
    if not new or new.issubset(_known):
        return
    with _known_lock:
        merged = set(_known) | new
        if len(merged) > MAX_KNOWN:
            return
        _known = tuple(sorted(merged, key=len, reverse=True))  # longest first: one secret may contain another


def forget_all() -> None:
    """For the tests."""
    global _known
    with _known_lock:
        _known = ()


def redact(text: str) -> str:
    """The text with every secret it shows replaced by [REDACTED]."""
    if not text:
        return text
    for value in _known:
        if value in text:
            text = text.replace(value, REDACTED)
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def redact_record(record: logging.LogRecord) -> None:
    """Cleans a record in place, once. Never raises: a record that can't be cleaned is logged as it is."""
    if getattr(record, "_keevah_redacted", False):
        return
    record._keevah_redacted = True
    try:
        if record.name == "uvicorn.access" and isinstance(record.args, tuple):
            # Uvicorn's access formatter reads the arguments (client, method, path, version, status) one by one.
            record.args = tuple(redact(a) if isinstance(a, str) else a for a in record.args)
        else:
            message = record.getMessage()
            clean = redact(message)
            if clean != message:
                record.msg, record.args = clean, ()
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = redact(record.exc_text)
        if record.stack_info:
            record.stack_info = redact(record.stack_info)
    except Exception:  # noqa: BLE001, S110  (logging must never fail because of this)
        pass


class RedactingFilter(logging.Filter):
    """The same cleaning as a filter, for handlers and loggers set up elsewhere. Never drops a record."""

    def filter(self, record: logging.LogRecord) -> bool:
        redact_record(record)
        return True


def install() -> None:
    """Every log record made from now on is cleaned as it is made, whichever logger or handler it goes to."""
    global _installed
    if _installed:
        return
    make = logging.getLogRecordFactory()

    def factory(*args, **kwargs) -> logging.LogRecord:
        record = make(*args, **kwargs)
        redact_record(record)
        return record

    logging.setLogRecordFactory(factory)
    _installed = True


def level_name(cfg) -> str:
    """LOG_LEVEL when set, otherwise INFO (production and development alike: DEBUG only when asked for)."""
    chosen = (getattr(cfg, "log_level", "") or "").strip().upper()
    return chosen if chosen in LEVELS else "INFO"


def _add_filter(target: logging.Filterer, flt: logging.Filter) -> None:
    if not any(isinstance(f, RedactingFilter) for f in target.filters):
        target.addFilter(flt)


def configure(cfg, *, handlers: list[logging.Handler] | None = None) -> None:
    """At start-up: redaction on, the secret settings remembered, the levels set, and a console handler on the root
    logger when it has none (the backend's own messages; uvicorn has handlers of its own)."""
    install()
    remember(*(getattr(cfg, name, None) for name in SECRET_SETTINGS))
    root = logging.getLogger()
    if handlers is not None:
        for handler in handlers:
            handler.setFormatter(logging.Formatter(FORMAT))
            root.addHandler(handler)
    elif not root.handlers:
        console = logging.StreamHandler(sys.stderr)
        console.setFormatter(logging.Formatter(FORMAT))
        root.addHandler(console)
    root.setLevel(level_name(cfg))
    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    flt = RedactingFilter()
    _add_filter(root, flt)
    for handler in root.handlers:
        _add_filter(handler, flt)
    for name in UVICORN_LOGGERS:
        logger = logging.getLogger(name)
        _add_filter(logger, flt)
        for handler in logger.handlers:
            _add_filter(handler, flt)
