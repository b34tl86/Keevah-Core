"""Nightly encrypted backups (System page → Backups) and what the restore script needs to read them.

- `archive`: builds the archive (a consistent database snapshot, the knowledge files, the failed-ingest folder,
  `.env` and a manifest of checksums), encrypts it to the age public key, and checks and unpacks one for a restore.
- `targets`: where archives go (`BackupTarget`); `FolderTarget` is a folder or a mounted NAS.
- `runner`: one backup run, its status, the "no success in 26 hours" check and the scheduler jobs.

Nothing here imports Keevah's settings at import time, so `scripts/restore_backup.py` can use `archive` on a fresh
machine that has no `.env` yet. The private key that opens an archive is never stored on the server.
"""


class BackupError(Exception):
    """A backup or restore that can't go on, with a plain reason fit for the System page."""
