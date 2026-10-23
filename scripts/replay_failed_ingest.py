"""Re-send call records the telephony service could not deliver (logs/failed_ingest/*.json).

Usage (from the project root, with the backend running):  python -m scripts.replay_failed_ingest
"""
import asyncio
import json
import sys
from pathlib import Path

DEFAULT_DIR = Path(__file__).resolve().parent.parent / "logs" / "failed_ingest"


async def replay(directory: Path, client) -> tuple[int, int]:
    """Returns (delivered, failed). Delivered files are deleted; everything else is kept."""
    if not directory.is_dir():
        return 0, 0
    delivered = failed = 0
    for path in sorted(directory.glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            ok = await client.ingest(int(record["tenant_id"]), record["payload"])
        except (ValueError, KeyError, TypeError):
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
