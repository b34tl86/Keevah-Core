"""Re-send call records the telephony service could not deliver (LOG_DIR/failed_ingest/*.json.enc; logs/ by default).

Records are Fernet-encrypted with DB_ENCRYPT_KEY, so run this with the same .env as the services.
Usage (from the project root, with the backend running):  python -m scripts.replay_failed_ingest
"""
import asyncio
import json
import sys
from pathlib import Path

from cryptography.fernet import InvalidToken

from backend.config import settings
from backend.services.crypto import decrypt_value

DEFAULT_DIR = Path(settings.log_dir) / "failed_ingest"


async def replay(directory: Path, client) -> tuple[int, int]:
    """Returns (delivered, failed). Delivered files are deleted; everything else is kept."""
    if not directory.is_dir():
        return 0, 0
    delivered = failed = 0
    for path in sorted(directory.glob("*.json.enc")):
        try:
            record = json.loads(decrypt_value(path.read_text(encoding="utf-8")))
            ok = await client.ingest(int(record["tenant_id"]), record["payload"])
        except (InvalidToken, ValueError, KeyError, TypeError):
            print(f"skipping unreadable record {path.name}", file=sys.stderr)
            ok = False
        if ok:
            path.unlink()
            delivered += 1
        else:
            failed += 1
    return delivered, failed


async def _main() -> int:
    from backend.config import settings
    from telephony.backend_client import BackendClient

    client = BackendClient(settings.backend_url, settings.internal_api_secret)
    try:
        delivered, failed = await replay(DEFAULT_DIR, client)
    finally:
        await client.aclose()
    print(f"Delivered {delivered} record(s); {failed} still pending in {DEFAULT_DIR}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
