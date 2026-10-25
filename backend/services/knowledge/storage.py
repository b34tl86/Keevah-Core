"""Uploaded files on disk, Fernet-encrypted, under settings.knowledge_dir/<tenant>/<source>/."""
from pathlib import Path

from backend.config import settings
from backend.services.crypto import decrypt_bytes, encrypt_bytes


def path_for(tenant_id: int, source_id: int, file_name: str) -> Path:
    # Only the extension of the client's name is kept: the rest is untrusted and could climb out of the folder.
    suffix = "".join(c for c in Path(file_name).suffix.lower() if c.isalnum() or c == ".")[:10]
    return Path(settings.knowledge_dir) / str(tenant_id) / str(source_id) / f"original{suffix}.enc"


def save(tenant_id: int, source_id: int, file_name: str, data: bytes) -> Path:
    path = path_for(tenant_id, source_id, file_name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encrypt_bytes(data))
    return path


def load(path: Path) -> bytes:
    return decrypt_bytes(Path(path).read_bytes())


def delete(path: Path) -> None:
    Path(path).unlink(missing_ok=True)
