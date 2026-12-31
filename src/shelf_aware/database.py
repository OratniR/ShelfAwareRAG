"""Unified InventoryDAO backed by SQLite v2 (Spatial Graph + FTS5 + Local ONNX Vectors).

Preserves backward-compatible method signatures used by rag_core.py, estimation.py, and scheduler.py
while supporting full v2 Digital Twin capabilities (UUIDs, quantities, expiry kinds, optimistic locking).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import sqlite3
import uuid
from typing import Any, Dict, List, Optional

from shelf_aware.ai.embedding_client import EmbeddingClient
from shelf_aware.constants import (
    BACKUP_DIR,
    EXPIRY_BEST_BEFORE,
    JST,
    SQLITE_DB_PATH,
    STATUS_ESTIMATED,
    STATUS_FAILED,
    STATUS_NON_FOOD,
    STATUS_UNPROCESSED,
)
from shelf_aware.db.migration import ensure_v2_database
from shelf_aware.db.schema import (
    delete_item_fts,
    normalize_search_text,
    parse_json_list,
    sync_item_fts,
)
from shelf_aware.db.search_repo import HybridSearchRepository
from shelf_aware.db.spatial_repo import SpatialRepository

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return dt.datetime.now(JST).isoformat()


class InventoryDAO:
    def __init__(self, use_embeddings: bool = True, use_chroma: bool | None = None):
        # Accept legacy `use_chroma` kwarg cleanly so existing callers/tests don't break
        if use_chroma is not None:
            use_embeddings = bool(use_chroma)

        self.conn = sqlite3.connect(str(SQLITE_DB_PATH), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON;")
        self.conn.execute("PRAGMA journal_mode = WAL;")
        self.conn.execute("PRAGMA busy_timeout = 5000;")

        # Non-destructive v1 -> v2 schema migration & default 1F floor creation
        ensure_v2_database(self.conn, backup_dir=BACKUP_DIR)

        self.embedding_client: EmbeddingClient | None = EmbeddingClient() if use_embeddings else None
        self.spatial = SpatialRepository(self.conn)
        self.search_repo = HybridSearchRepository(self.conn, embedding_client=self.embedding_client)

    # ------------------------------------------------------------------
    # Embedding Helper & Versioning (F-07)
    # ------------------------------------------------------------------

    def _compute_embedding(self, passage: str) -> tuple[bytes | None, str | None]:
        if self.embedding_client is None or not passage.strip():
            return None, None
        try:
            vec = self.embedding_client.embed_passages([passage])[0]
            return EmbeddingClient.to_blob(vec), self.embedding_client.version
        except Exception as e:
            logger.warning(f"Embedding skipped for passage '{passage[:40]}': {e}")
            return None, None

    def needs_embedding_reindex(self) -> bool:
        if self.embedding_client is None:
            return False
        row = self.conn.execute("SELECT value FROM system_meta WHERE key = 'embedding_model_id'").fetchone()
        if not row or row["value"] != self.embedding_client.version:
            return True
        missing = self.conn.execute(
            "SELECT 1 FROM items WHERE embedding IS NULL OR embedding_version != ? LIMIT 1",
            (self.embedding_client.version,),
        ).fetchone()
        return missing is not None

    def reindex_stale_embeddings(self, batch_size: int = 64) -> int:
        """Recompute vectors for items/annotations whose embedding_version differs from current model."""
        if self.embedding_client is None:
            return 0
        ver = self.embedding_client.version
        rows = self.conn.execute(
            """
            SELECT id, name, aliases_json, visual_desc, notes, legacy_location
            FROM items
            WHERE embedding IS NULL OR embedding_version IS NULL OR embedding_version != ?
            """,
            (ver,),
        ).fetchall()

        updated = 0
        for i in range(0, len(rows), batch_size):
            chunk = rows[i : i + batch_size]
            passages = [
                self._build_passage(
                    r["name"],
                    parse_json_list(r["aliases_json"]),
                    r["visual_desc"],
                    r["notes"],
                    r["legacy_location"],
                )
                for r in chunk
            ]
            vecs = self.embedding_client.embed_passages(passages)
            with self.conn:
                for r, vec in zip(chunk, vecs):
                    self.conn.execute(
                        "UPDATE items SET embedding = ?, embedding_version = ? WHERE id = ?",
                        (EmbeddingClient.to_blob(vec), ver, r["id"]),
                    )
                    updated += 1

        # Annotations too
        ann_rows = self.conn.execute(
            "SELECT id, label_text FROM photo_annotations WHERE embedding IS NULL OR embedding_version != ?",
            (ver,),
        ).fetchall()
        if ann_rows:
            vecs = self.embedding_client.embed_passages([r["label_text"] for r in ann_rows])
            with self.conn:
                for r, vec in zip(ann_rows, vecs):
                    self.conn.execute(
                        "UPDATE photo_annotations SET embedding = ?, embedding_version = ? WHERE id = ?",
                        (EmbeddingClient.to_blob(vec), ver, r["id"]),
                    )
                    updated += 1

        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO system_meta (key, value, updated_at) VALUES ('embedding_model_id', ?, ?)",
                (ver, _now_iso()),
            )
            self.conn.execute(
                "INSERT OR REPLACE INTO system_meta (key, value, updated_at) VALUES ('embedding_dim', ?, ?)",
                (str(self.embedding_client.dim), _now_iso()),
            )
        return updated

    @staticmethod
    def _build_passage(
        name: str,
        aliases: list[str] | None = None,
        visual_desc: str = "",
        notes: str = "",
        location_text: str = "",
    ) -> str:
        parts = [name]
        if aliases:
            parts.append(" ".join(aliases))
        if visual_desc:
            parts.append(visual_desc)
        if notes:
            parts.append(notes)
        if location_text:
            parts.append(f"場所: {location_text}")
        return " / ".join(p for p in parts if p)

    # ------------------------------------------------------------------
    # Item Lookup Helper (supports both UUID `id` and legacy `name`)
    # ------------------------------------------------------------------

    def _resolve_item_row(self, item_id_or_name: str) -> Optional[Dict[str, Any]]:
        row = self.conn.execute("SELECT * FROM items WHERE id = ?", (item_id_or_name,)).fetchone()
        if row:
            return dict(row)
        row = self.conn.execute(
            "SELECT * FROM items WHERE name = ? ORDER BY updated_at DESC LIMIT 1",
            (item_id_or_name,),
        ).fetchone()
        return dict(row) if row else None

    def get_item(self, item_id: str) -> Optional[Dict[str, Any]]:
        return self._resolve_item_row(item_id)

    def get_all_items(self, sort_by_date: bool = True) -> List[Dict[str, Any]]:
        order = "DESC" if sort_by_date else "ASC"
        cursor = self.conn.execute(f"SELECT * FROM items ORDER BY updated_at {order}")
        return [dict(row) for row in cursor.fetchall()]

    # ------------------------------------------------------------------
    # Item Add / Update / Move / Quantity / Delete
    # ------------------------------------------------------------------

    def add_or_update_item(
        self,
        name: str,
        location: str,
        *,
        room_id: str | None = None,
        furniture_id: str | None = None,
        compartment_id: str | None = None,
        category: str = "other",
        aliases: list[str] | None = None,
        visual_desc: str = "",
        notes: str = "",
        quantity: int = 1,
        quantity_unit: str = "",
        snapshot_id: str | None = None,
        bboxes: list[dict[str, float]] | None = None,
        pin_x: float | None = None,
        pin_y: float | None = None,
        crop_thumb_path: str | None = None,
        expiry_date: str | None = None,
        expiry_kind: str = EXPIRY_BEST_BEFORE,
        is_estimated: int | None = None,
        reset_expiry_on_conflict: bool = True,
    ) -> Dict[str, Any]:
        """Add a new item or update an existing one by (name, compartment_id) or name.

        When called from Siri (`add`), re-registering an existing item treats it as fresh stock
        and resets expiry estimation (preserving v1 semantics).
        """
        now = _now_iso()
        clean_name = name.strip()
        aliases_list = aliases or []
        loc_path = self.spatial.build_location_path(room_id, furniture_id, compartment_id, location)
        search_norm = normalize_search_text(clean_name, aliases_list, visual_desc, notes, loc_path, location)
        passage = self._build_passage(clean_name, aliases_list, visual_desc, notes, loc_path)
        emb_blob, emb_ver = self._compute_embedding(passage)

        # Match existing item in same compartment or by name (for Siri v1 compatibility)
        if compartment_id:
            existing_row = self.conn.execute(
                "SELECT * FROM items WHERE name = ? AND compartment_id = ? LIMIT 1",
                (clean_name, compartment_id),
            ).fetchone()
        else:
            existing_row = self.conn.execute(
                "SELECT * FROM items WHERE name = ? ORDER BY updated_at DESC LIMIT 1",
                (clean_name,),
            ).fetchone()

        bboxes_list = bboxes or []
        if pin_x is None and bboxes_list:
            pin_x = round((bboxes_list[0]["xmin"] + bboxes_list[0]["xmax"]) / 2.0, 4)
            pin_y = round((bboxes_list[0]["ymin"] + bboxes_list[0]["ymax"]) / 2.0, 4)

        if existing_row:
            ex = dict(existing_row)
            item_id = ex["id"]
            merged_aliases = sorted(set(parse_json_list(ex.get("aliases_json")) + aliases_list))
            search_norm = normalize_search_text(clean_name, merged_aliases, visual_desc or ex["visual_desc"], notes or ex["notes"], loc_path, location)

            new_expiry = expiry_date if expiry_date is not None else (None if reset_expiry_on_conflict else ex["expiry_date"])
            new_status = (
                is_estimated
                if is_estimated is not None
                else (STATUS_UNPROCESSED if reset_expiry_on_conflict else ex["is_estimated"])
            )
            new_attempts = 0 if (reset_expiry_on_conflict and is_estimated is None) else ex["attempt_count"]
            new_error = None if reset_expiry_on_conflict else ex["last_error"]

            with self.conn:
                self.conn.execute(
                    """
                    UPDATE items
                    SET search_norm = ?, category = ?, aliases_json = ?,
                        visual_desc = ?, notes = ?, quantity = ?, quantity_unit = ?,
                        room_id = COALESCE(?, room_id),
                        furniture_id = COALESCE(?, furniture_id),
                        compartment_id = COALESCE(?, compartment_id),
                        legacy_location = ?,
                        snapshot_id = COALESCE(?, snapshot_id),
                        bboxes_json = ?,
                        pin_x = COALESCE(?, pin_x),
                        pin_y = COALESCE(?, pin_y),
                        crop_thumb_path = COALESCE(?, crop_thumb_path),
                        expiry_date = ?, expiry_kind = ?, is_estimated = ?,
                        attempt_count = ?, last_error = ?,
                        embedding = COALESCE(?, embedding),
                        embedding_version = COALESCE(?, embedding_version),
                        version = version + 1,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        search_norm,
                        category if category != "other" else ex["category"],
                        json.dumps(merged_aliases, ensure_ascii=False),
                        visual_desc or ex["visual_desc"],
                        notes or ex["notes"],
                        max(1, int(quantity)),
                        quantity_unit or ex["quantity_unit"],
                        room_id,
                        furniture_id,
                        compartment_id,
                        location,
                        snapshot_id,
                        json.dumps(bboxes_list, ensure_ascii=False) if bboxes_list else ex["bboxes_json"],
                        pin_x,
                        pin_y,
                        crop_thumb_path,
                        new_expiry,
                        expiry_kind or ex["expiry_kind"],
                        new_status,
                        new_attempts,
                        new_error,
                        emb_blob,
                        emb_ver,
                        now,
                        item_id,
                    ),
                )
                sync_item_fts(self.conn, item_id, search_norm)
            return dict(self.conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone())

        item_id = str(uuid.uuid4())
        status_val = is_estimated if is_estimated is not None else STATUS_UNPROCESSED
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO items (
                    id, name, search_norm, category, aliases_json, visual_desc, notes,
                    quantity, quantity_unit, room_id, furniture_id, compartment_id,
                    legacy_location, snapshot_id, bboxes_json, pin_x, pin_y, crop_thumb_path,
                    expiry_date, expiry_kind, is_estimated, attempt_count,
                    embedding, embedding_version, version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, 1, ?, ?)
                """,
                (
                    item_id,
                    clean_name,
                    search_norm,
                    category,
                    json.dumps(aliases_list, ensure_ascii=False),
                    visual_desc,
                    notes,
                    max(1, int(quantity)),
                    quantity_unit,
                    room_id,
                    furniture_id,
                    compartment_id,
                    location,
                    snapshot_id,
                    json.dumps(bboxes_list, ensure_ascii=False),
                    pin_x,
                    pin_y,
                    crop_thumb_path,
                    expiry_date,
                    expiry_kind,
                    status_val,
                    emb_blob,
                    emb_ver,
                    now,
                    now,
                ),
            )
            sync_item_fts(self.conn, item_id, search_norm)
        return dict(self.conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone())

    def move_item(
        self,
        item_id_or_name: str,
        *,
        location: str = "",
        room_id: str | None = None,
        furniture_id: str | None = None,
        compartment_id: str | None = None,
    ) -> Optional[Dict[str, Any]]:
        """Move an item to a new spatial location WITHOUT resetting its expiry date."""
        row = self._resolve_item_row(item_id_or_name)
        if not row:
            return None
        now = _now_iso()
        loc_path = self.spatial.build_location_path(room_id, furniture_id, compartment_id, location)
        aliases = parse_json_list(row.get("aliases_json"))
        search_norm = normalize_search_text(row["name"], aliases, row["visual_desc"], row["notes"], loc_path, location)
        emb_blob, emb_ver = self._compute_embedding(
            self._build_passage(row["name"], aliases, row["visual_desc"], row["notes"], loc_path)
        )
        with self.conn:
            self.conn.execute(
                """
                UPDATE items
                SET room_id = ?, furniture_id = ?, compartment_id = ?, legacy_location = ?,
                    search_norm = ?, embedding = COALESCE(?, embedding),
                    embedding_version = COALESCE(?, embedding_version),
                    version = version + 1, updated_at = ?
                WHERE id = ?
                """,
                (room_id, furniture_id, compartment_id, location, search_norm, emb_blob, emb_ver, now, row["id"]),
            )
            sync_item_fts(self.conn, row["id"], search_norm)
        return dict(self.conn.execute("SELECT * FROM items WHERE id = ?", (row["id"],)).fetchone())

    def adjust_quantity(self, item_id: str, delta: int) -> tuple[str, Optional[Dict[str, Any]]]:
        """Adjust quantity by delta (+1/-1). If quantity reaches <= 0, deletes the item.

        Returns ("deleted", old_row) or ("updated", new_row) or ("not_found", None).
        """
        row = self._resolve_item_row(item_id)
        if not row:
            return "not_found", None
        new_qty = int(row.get("quantity") or 1) + delta
        if new_qty <= 0:
            self.delete_item(row["id"])
            return "deleted", row
        now = _now_iso()
        with self.conn:
            self.conn.execute(
                "UPDATE items SET quantity = ?, version = version + 1, updated_at = ? WHERE id = ?",
                (new_qty, now, row["id"]),
            )
        updated = dict(self.conn.execute("SELECT * FROM items WHERE id = ?", (row["id"],)).fetchone())
        return "updated", updated

    def patch_item(
        self,
        item_id: str,
        updates: dict[str, Any],
        expected_version: int | None = None,
    ) -> tuple[str, Optional[Dict[str, Any]]]:
        """Partially update an item with optimistic locking and automatic alias mining on rename."""
        row = self._resolve_item_row(item_id)
        if not row:
            return "not_found", None
        if expected_version is not None and int(row["version"]) != expected_version:
            return "conflict", row

        new_name = str(updates.get("name", row["name"])).strip() or row["name"]
        aliases = parse_json_list(row.get("aliases_json"))
        if "aliases" in updates and isinstance(updates["aliases"], list):
            aliases = [str(a).strip() for a in updates["aliases"] if str(a).strip()]
        # Alias mining: if user renames an item, retain old name as searchable alias
        if new_name != row["name"] and row["name"] not in aliases:
            aliases.append(row["name"])

        room_id = updates.get("room_id", row["room_id"])
        furniture_id = updates.get("furniture_id", row["furniture_id"])
        compartment_id = updates.get("compartment_id", row["compartment_id"])
        legacy_loc = updates.get("legacy_location", row["legacy_location"])
        visual_desc = updates.get("visual_desc", row["visual_desc"])
        notes = updates.get("notes", row["notes"])
        category = updates.get("category", row["category"])
        quantity = max(1, int(updates.get("quantity", row["quantity"])))
        quantity_unit = updates.get("quantity_unit", row["quantity_unit"])
        expiry_date = updates.get("expiry_date", row["expiry_date"])
        expiry_kind = updates.get("expiry_kind", row["expiry_kind"])
        is_estimated = int(updates.get("is_estimated", row["is_estimated"]))
        pin_x = updates.get("pin_x", row["pin_x"])
        pin_y = updates.get("pin_y", row["pin_y"])
        bboxes_json = (
            json.dumps(updates["bboxes"], ensure_ascii=False)
            if "bboxes" in updates and isinstance(updates["bboxes"], list)
            else row["bboxes_json"]
        )

        loc_path = self.spatial.build_location_path(room_id, furniture_id, compartment_id, legacy_loc)
        search_norm = normalize_search_text(new_name, aliases, visual_desc, notes, loc_path, legacy_loc)
        emb_blob, emb_ver = self._compute_embedding(
            self._build_passage(new_name, aliases, visual_desc, notes, loc_path)
        )
        now = _now_iso()
        attempt_count = 0 if is_estimated == STATUS_UNPROCESSED else row["attempt_count"]
        last_error = None if is_estimated == STATUS_UNPROCESSED else row["last_error"]

        with self.conn:
            self.conn.execute(
                """
                UPDATE items
                SET name = ?, search_norm = ?, category = ?, aliases_json = ?,
                    visual_desc = ?, notes = ?, quantity = ?, quantity_unit = ?,
                    room_id = ?, furniture_id = ?, compartment_id = ?, legacy_location = ?,
                    bboxes_json = ?, pin_x = ?, pin_y = ?,
                    expiry_date = ?, expiry_kind = ?, is_estimated = ?,
                    attempt_count = ?, last_error = ?,
                    embedding = COALESCE(?, embedding),
                    embedding_version = COALESCE(?, embedding_version),
                    version = version + 1, updated_at = ?
                WHERE id = ?
                """,
                (
                    new_name,
                    search_norm,
                    category,
                    json.dumps(aliases, ensure_ascii=False),
                    visual_desc,
                    notes,
                    quantity,
                    quantity_unit,
                    room_id,
                    furniture_id,
                    compartment_id,
                    legacy_loc,
                    bboxes_json,
                    pin_x,
                    pin_y,
                    expiry_date,
                    expiry_kind,
                    is_estimated,
                    attempt_count,
                    last_error,
                    emb_blob,
                    emb_ver,
                    now,
                    row["id"],
                ),
            )
            sync_item_fts(self.conn, row["id"], search_norm)
        return "ok", dict(self.conn.execute("SELECT * FROM items WHERE id = ?", (row["id"],)).fetchone())

    def delete_item(self, item_id_or_name: str) -> Optional[Dict[str, Any]]:
        row = self._resolve_item_row(item_id_or_name)
        if not row:
            return None
        with self.conn:
            self.conn.execute("DELETE FROM items WHERE id = ?", (row["id"],))
            delete_item_fts(self.conn, row["id"])
        return row

    # Legacy compatibility shims (no-op for Chroma since unified into SQLite)
    def delete_item_from_sqlite(self, item_id: str):
        self.delete_item(item_id)

    def process_pending_deletions(self) -> int:
        return 0

    # ------------------------------------------------------------------
    # Estimation Status & Backfill (v1 compatible)
    # ------------------------------------------------------------------

    def update_expiry(
        self,
        item_id: str,
        expiry_date: str,
        is_estimated: bool = True,
        expiry_kind: str | None = None,
    ):
        row = self._resolve_item_row(item_id)
        if not row:
            return
        with self.conn:
            self.conn.execute(
                """
                UPDATE items
                SET expiry_date = ?, expiry_kind = COALESCE(?, expiry_kind), is_estimated = ?,
                    attempt_count = attempt_count + 1,
                    last_attempted_at = ?, last_error = NULL
                WHERE id = ?
                """,
                (
                    expiry_date,
                    expiry_kind,
                    STATUS_ESTIMATED if is_estimated else STATUS_UNPROCESSED,
                    _now_iso(),
                    row["id"],
                ),
            )

    def mark_as_non_food(self, item_id: str):
        row = self._resolve_item_row(item_id)
        if not row:
            return
        with self.conn:
            self.conn.execute(
                """
                UPDATE items
                SET is_estimated = ?, attempt_count = attempt_count + 1,
                    last_attempted_at = ?, last_error = NULL
                WHERE id = ?
                """,
                (STATUS_NON_FOOD, _now_iso(), row["id"]),
            )

    def mark_estimation_failed(self, item_id: str, error: str):
        row = self._resolve_item_row(item_id)
        if not row:
            return
        with self.conn:
            self.conn.execute(
                """
                UPDATE items
                SET is_estimated = ?, attempt_count = attempt_count + 1,
                    last_attempted_at = ?, last_error = ?
                WHERE id = ?
                """,
                (STATUS_FAILED, _now_iso(), (error or "")[:200], row["id"]),
            )

    def update_item_state(self, item_id: str, expiry_date: Optional[str], is_estimated: int):
        row = self._resolve_item_row(item_id)
        if not row:
            return
        now = _now_iso()
        with self.conn:
            if is_estimated == STATUS_UNPROCESSED:
                self.conn.execute(
                    """
                    UPDATE items
                    SET expiry_date = ?, is_estimated = ?, updated_at = ?,
                        attempt_count = 0, last_error = NULL
                    WHERE id = ?
                      AND (expiry_date IS NOT ? OR is_estimated IS NOT ?)
                    """,
                    (expiry_date, is_estimated, now, row["id"], expiry_date, is_estimated),
                )
            else:
                self.conn.execute(
                    """
                    UPDATE items
                    SET expiry_date = ?, is_estimated = ?, updated_at = ?
                    WHERE id = ?
                      AND (expiry_date IS NOT ? OR is_estimated IS NOT ?)
                    """,
                    (expiry_date, is_estimated, now, row["id"], expiry_date, is_estimated),
                )

    def get_items_for_backfill(self, limit: int = 5, max_attempts: int = 3) -> List[Dict[str, Any]]:
        cursor = self.conn.execute(
            """
            SELECT * FROM items
            WHERE is_estimated IN (?, ?) AND attempt_count < ?
            ORDER BY is_estimated ASC, attempt_count ASC, updated_at DESC
            LIMIT ?
            """,
            (STATUS_UNPROCESSED, STATUS_FAILED, max_attempts, limit),
        )
        return [dict(row) for row in cursor.fetchall()]

    # ------------------------------------------------------------------
    # API Usage Quotas (Monthly for Brave Search, Daily for Free VLMs)
    # ------------------------------------------------------------------

    def check_and_increment_usage(self, service_name: str, limit: int, period_type: str = "month") -> bool:
        now = dt.datetime.now(JST)
        period_str = now.strftime("%Y-%m-%d") if period_type == "day" else now.strftime("%Y-%m")
        key = f"{service_name}:{period_str}"

        with self.conn:
            row = self.conn.execute("SELECT count FROM api_usage WHERE period = ?", (key,)).fetchone()
            current_count = int(row["count"]) if row else 0
            if not row:
                self.conn.execute(
                    "INSERT INTO api_usage (period, service, count, updated_at) VALUES (?, ?, 0, ?)",
                    (key, service_name, now.isoformat()),
                )
            if current_count >= limit:
                return False
            self.conn.execute(
                "UPDATE api_usage SET count = count + 1, updated_at = ? WHERE period = ?",
                (now.isoformat(), key),
            )
            return True

    def get_current_usage(self, service_name: str, period_type: str = "month") -> int:
        now = dt.datetime.now(JST)
        period_str = now.strftime("%Y-%m-%d") if period_type == "day" else now.strftime("%Y-%m")
        key = f"{service_name}:{period_str}"
        row = self.conn.execute("SELECT count FROM api_usage WHERE period = ?", (key,)).fetchone()
        return int(row["count"]) if row else 0

    def reset_all_locations(self, placeholder: str = "未設定") -> int:
        now = _now_iso()
        with self.conn:
            cursor = self.conn.execute(
                """
                UPDATE items
                SET room_id = NULL, furniture_id = NULL, compartment_id = NULL,
                    legacy_location = ?, snapshot_id = NULL, bboxes_json = '[]',
                    pin_x = NULL, pin_y = NULL, updated_at = ?
                """,
                (placeholder, now),
            )
            return cursor.rowcount
