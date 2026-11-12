import hashlib
import hmac
from functools import lru_cache

from cryptography.fernet import Fernet

from backend import log_safety
from backend.config import settings


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    return Fernet(settings.db_encrypt_key.encode())


def encrypt_value(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def decrypt_value(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()


def decrypt_secret(token: str) -> str:
    """decrypt_value for a key or password: the value is also kept out of the logs from now on."""
    value = decrypt_value(token)
    log_safety.remember(value)
    return value


@lru_cache(maxsize=1)
def _digest_key() -> bytes:
    return hashlib.sha256(b"keevah-codes:" + settings.db_encrypt_key.encode()).digest()


def keyed_digest(*parts: object) -> str:
    """HMAC-SHA256 for short codes (emailed codes, recovery codes). Six digits hashed plainly could be reversed
    from a leaked database in seconds; without the key they can't. Tied to DB_ENCRYPT_KEY, like the secrets."""
    message = "\x1f".join(str(p) for p in parts).encode()
    return hmac.new(_digest_key(), message, hashlib.sha256).hexdigest()


def encrypt_bytes(data: bytes) -> bytes:
    """For uploaded files; same key as the text helpers."""
    return _fernet().encrypt(data)


def decrypt_bytes(token: bytes) -> bytes:
    return _fernet().decrypt(token)
