"""Automatic, non-destructive schema migration from ShelfAware v1.0 to v2.0."""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3
import uuid
from pathlib import Path

from shelf_aware.constants import BACKUP_DIR, EXPIRY_BEST_BEFORE, JST
from shelf_aware.db.backup import create_online_backup
from shelf_aware.db.schema import SCHEMA_VERSION, create_v2_schema, normalize_search_text, sync_item_fts

logger = logging.getLogger(__name__)


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def is_v1_items_table(conn: sqlite3.Connection) -> bool:
    """Detect v1 schema where `items` has `id` (item name) and `location`, without `name`."""
    if not _table_exists(conn, "items"):
        return False
    cols = _table_columns(conn, "items")
    return "location" in cols and "name" not in cols


def ensure_v2_database(conn: sqlite3.Connection, backup_dir: Path | None = None) -> int:
    """Ensure the database is on v2 schema, migrating v1 items losslessly if present.

    Returns the number of v1 items migrated (0 if already v2 or fresh DB).
    """
    migrated = 0
    now = dt.datetime.now(JST).isoformat()

    if is_v1_items_table(conn):
        logger.info("Detected v1 ShelfAware database. Backing up and migrating to v2 schema...")
        create_online_backup(conn, backup_dir=backup_dir or BACKUP_DIR, prefix="inventory_v1_pre_migration")

        v1_cols = _table_columns(conn, "items")
        select_cols = [
            "id",
            "location",
            "updated_at",
            "created_at" if "created_at" in v1_cols else "updated_at AS created_at",
            "expiry_date" if "expiry_date" in v1_cols else "NULL AS expiry_date",
            "is_estimated" if "is_estimated" in v1_cols else "0 AS is_estimated",
            "attempt_count" if "attempt_count" in v1_cols else "0 AS attempt_count",
            "last_error" if "last_error" in v1_cols else "NULL AS last_error",
            "last_attempted_at" if "last_attempted_at" in v1_cols else "NULL AS last_attempted_at",
        ]
        conn.row_factory = sqlite3.Row
        old_rows = [dict(r) for r in conn.execute(f"SELECT {', '.join(select_cols)} FROM items").fetchall()]

        with conn:
            archive_name = f"items_v1_archive_{dt.datetime.now(JST).strftime('%Y%m%d_%H%M%S')}"
            conn.execute(f"ALTER TABLE items RENAME TO {archive_name}")

        create_v2_schema(conn)

        with conn:
            for row in old_rows:
                item_uuid = str(uuid.uuid4())
                name = str(row["id"]).strip()
                legacy_loc = str(row.get("location") or "").strip()
                updated_at = str(row.get("updated_at") or now)
                created_at = str(row.get("created_at") or updated_at)
                expiry_raw = row.get("expiry_date")
                expiry_date = str(expiry_raw)[:10] if expiry_raw else None
                search_norm = normalize_search_text(name, legacy_loc)

                conn.execute(
                    """
                    INSERT INTO items (
                        id, name, search_norm, category, aliases_json, visual_desc, notes,
                        quantity, quantity_unit, legacy_location,
                        expiry_date, expiry_kind, is_estimated, attempt_count,
                        last_error, last_attempted_at, created_at, updated_at
                    ) VALUES (?, ?, ?, 'other', '[]', '', '', 1, '', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item_uuid,
                        name,
                        search_norm,
                        legacy_loc,
                        expiry_date,
                        EXPIRY_BEST_BEFORE,
                        int(row.get("is_estimated") or 0),
                        int(row.get("attempt_count") or 0),
                        row.get("last_error"),
                        row.get("last_attempted_at"),
                        created_at,
                        updated_at,
                    ),
                )
                sync_item_fts(conn, item_uuid, search_norm)
                migrated += 1

        logger.info(f"Migrated {migrated} items from v1 to v2 schema (archive preserved).")
    else:
        create_v2_schema(conn)

    # Ensure at least one default floor ("1F") exists so spatial editing works immediately
    floor_count = conn.execute("SELECT COUNT(*) FROM floors").fetchone()[0]
    if floor_count == 0:
        with conn:
            conn.execute(
                """
                INSERT INTO floors (id, name, level_order, width_m, depth_m, px_per_meter, version, created_at, updated_at)
                VALUES (?, '1F', 1, 10.0, 8.0, 100.0, 1, ?, ?)
                """,
                ("floor-1f", now, now),
            )

    # Record schema version in system_meta
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO system_meta (key, value, updated_at) VALUES ('schema_version', ?, ?)",
            (str(SCHEMA_VERSION), now),
        )

    return migrated
