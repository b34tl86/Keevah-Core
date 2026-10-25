"""Uploaded files on disk, Fernet-encrypted, under settings.knowledge_dir/<tenant>/<source>/."""
from pathlib import Path

from backend.config import settings
from backend.services.crypto import decrypt_bytes, encrypt_bytes


def save(tenant_id: int, source_id: int, file_name: str, data: bytes) -> Path:
    # Only the extension of the client's name is kept: the rest is untrusted and could climb out of the folder.
    suffix = "".join(c for c in Path(file_name).suffix.lower() if c.isalnum() or c == ".")[:10]
    folder = Path(settings.knowledge_dir) / str(tenant_id) / str(source_id)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"original{suffix}.enc"
    path.write_bytes(encrypt_bytes(data))
    return path


def load(path: Path) -> bytes:
    return decrypt_bytes(Path(path).read_bytes())


def delete(path: Path) -> None:
    Path(path).unlink(missing_ok=True)
