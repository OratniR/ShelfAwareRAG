"""Online SQLite backup utility with daily/weekly retention rotation."""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3
from pathlib import Path

from shelf_aware.constants import BACKUP_DIR, JST

logger = logging.getLogger(__name__)


def create_online_backup(
    source_conn: sqlite3.Connection,
    backup_dir: Path | None = None,
    prefix: str = "inventory_daily",
) -> Path:
    """Safely back up a live WAL-mode SQLite database using sqlite3.Connection.backup()."""
    out_dir = Path(backup_dir or BACKUP_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(JST).strftime("%Y%m%d_%H%M%S")
    dest_path = out_dir / f"{prefix}_{stamp}.db"

    dest_conn = sqlite3.connect(str(dest_path))
    try:
        source_conn.backup(dest_conn)
    finally:
        dest_conn.close()

    logger.info(f"Created online SQLite backup: {dest_path}")
    return dest_path


def rotate_backups(
    backup_dir: Path | None = None,
    prefix: str = "inventory_daily",
    retain_daily: int = 7,
    retain_weekly: int = 4,
) -> int:
    """Keep the latest `retain_daily` backups plus up to `retain_weekly` Sunday snapshots."""
    out_dir = Path(backup_dir or BACKUP_DIR)
    if not out_dir.exists():
        return 0

    files = sorted(out_dir.glob(f"{prefix}_*.db"), key=lambda p: p.name, reverse=True)
    keep: set[Path] = set(files[:retain_daily])

    weekly_kept = 0
    for f in files[retain_daily:]:
        # Filename: <prefix>_YYYYMMDD_HHMMSS.db
        parts = f.stem.split("_")
        if len(parts) >= 2 and len(parts[-2]) == 8 and parts[-2].isdigit():
            try:
                d = dt.datetime.strptime(parts[-2], "%Y%m%d").date()
                if d.weekday() == 6 and weekly_kept < retain_weekly:
                    keep.add(f)
                    weekly_kept += 1
            except ValueError:
                pass

    removed = 0
    for f in files:
        if f not in keep:
            try:
                f.unlink()
                removed += 1
            except OSError as e:
                logger.warning(f"Failed to remove old backup {f}: {e}")
    return removed
