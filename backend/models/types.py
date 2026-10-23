import json
from typing import Any

from sqlalchemy import Text
from sqlalchemy.types import TypeDecorator

from backend.services.crypto import decrypt_value, encrypt_value


class EncryptedText(TypeDecorator):
    """Text column transparently Fernet-encrypted at rest."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: str | None, dialect) -> str | None:
        return None if value is None else encrypt_value(value)

    def process_result_value(self, value: str | None, dialect) -> str | None:
        return None if value is None else decrypt_value(value)


class EncryptedJSON(TypeDecorator):
    """JSON-serialisable value, Fernet-encrypted at rest."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: Any, dialect) -> str | None:
        return None if value is None else encrypt_value(json.dumps(value))

    def process_result_value(self, value: str | None, dialect) -> Any:
        return None if value is None else json.loads(decrypt_value(value))
