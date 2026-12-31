"""SQLite v2 schema definition for ShelfAware Home Digital Twin."""

from __future__ import annotations

import json
import sqlite3
import unicodedata

SCHEMA_VERSION = 2


def normalize_search_text(*parts: str | list[str] | None) -> str:
    """Build NFKC-normalized, lowercased searchable text for 1-2 char lexical scan & FTS5."""
    tokens: list[str] = []
    for part in parts:
        if part is None:
            continue
        if isinstance(part, list):
            for sub in part:
                if sub:
                    tokens.append(str(sub))
        else:
            s = str(part).strip()
            if s:
                tokens.append(s)
    joined = " ".join(tokens)
    return unicodedata.normalize("NFKC", joined).lower().strip()


def parse_json_list(raw: str | None) -> list:
    if not raw:
        return []
    try:
        val = json.loads(raw)
        return val if isinstance(val, list) else []
    except (json.JSONDecodeError, TypeError):
        return []


def create_v2_schema(conn: sqlite3.Connection) -> None:
    """Create all v2 tables, indexes, and FTS5 trigram virtual tables."""
    with conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS system_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS floors (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                level_order INTEGER NOT NULL DEFAULT 1,
                floorplan_image_path TEXT,
                width_m REAL NOT NULL DEFAULT 10.0,
                depth_m REAL NOT NULL DEFAULT 8.0,
                px_per_meter REAL NOT NULL DEFAULT 100.0,
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS rooms (
                id TEXT PRIMARY KEY,
                floor_id TEXT NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                room_type TEXT NOT NULL DEFAULT 'other',
                aliases_json TEXT NOT NULL DEFAULT '[]',
                polygon_json TEXT NOT NULL DEFAULT '[]',
                wall_height_m REAL NOT NULL DEFAULT 2.4,
                color_hex TEXT NOT NULL DEFAULT '#e2e8f0',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_rooms_floor ON rooms(floor_id);

            CREATE TABLE IF NOT EXISTS furniture (
                id TEXT PRIMARY KEY,
                room_id TEXT NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                furniture_type TEXT NOT NULL DEFAULT 'shelf',
                aliases_json TEXT NOT NULL DEFAULT '[]',
                x_m REAL NOT NULL DEFAULT 1.0,
                y_m REAL NOT NULL DEFAULT 1.0,
                width_m REAL NOT NULL DEFAULT 0.8,
                depth_m REAL NOT NULL DEFAULT 0.4,
                height_m REAL NOT NULL DEFAULT 1.2,
                elevation_m REAL NOT NULL DEFAULT 0.0,
                rotation_deg REAL NOT NULL DEFAULT 0.0,
                color_hex TEXT NOT NULL DEFAULT '#94a3b8',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_furniture_room ON furniture(room_id);

            CREATE TABLE IF NOT EXISTS compartments (
                id TEXT PRIMARY KEY,
                furniture_id TEXT NOT NULL REFERENCES furniture(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                level_index INTEGER NOT NULL DEFAULT 0,
                relative_z_ratio REAL NOT NULL DEFAULT 0.5,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_compartments_furniture ON compartments(furniture_id);

            CREATE TABLE IF NOT EXISTS photo_snapshots (
                id TEXT PRIMARY KEY,
                room_id TEXT REFERENCES rooms(id) ON DELETE SET NULL,
                furniture_id TEXT REFERENCES furniture(id) ON DELETE SET NULL,
                compartment_id TEXT REFERENCES compartments(id) ON DELETE SET NULL,
                image_path TEXT NOT NULL,
                vlm_image_path TEXT NOT NULL,
                thumb_path TEXT NOT NULL,
                orig_width_px INTEGER NOT NULL DEFAULT 0,
                orig_height_px INTEGER NOT NULL DEFAULT 0,
                is_cloud_analyzed INTEGER NOT NULL DEFAULT 0,
                is_latest INTEGER NOT NULL DEFAULT 1,
                captured_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_snapshots_compartment ON photo_snapshots(compartment_id);
            CREATE INDEX IF NOT EXISTS idx_snapshots_furniture ON photo_snapshots(furniture_id);

            CREATE TABLE IF NOT EXISTS analysis_jobs (
                id TEXT PRIMARY KEY,
                job_type TEXT NOT NULL,
                content_sha256 TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'queued',
                snapshot_id TEXT REFERENCES photo_snapshots(id) ON DELETE SET NULL,
                floor_id TEXT REFERENCES floors(id) ON DELETE SET NULL,
                result_json TEXT,
                error_detail TEXT,
                created_at TEXT NOT NULL,
                finished_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_jobs_sha ON analysis_jobs(job_type, content_sha256, created_at);

            CREATE TABLE IF NOT EXISTS items (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                search_norm TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT 'other',
                aliases_json TEXT NOT NULL DEFAULT '[]',
                visual_desc TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                quantity INTEGER NOT NULL DEFAULT 1,
                quantity_unit TEXT NOT NULL DEFAULT '',
                room_id TEXT REFERENCES rooms(id) ON DELETE SET NULL,
                furniture_id TEXT REFERENCES furniture(id) ON DELETE SET NULL,
                compartment_id TEXT REFERENCES compartments(id) ON DELETE SET NULL,
                legacy_location TEXT NOT NULL DEFAULT '',
                snapshot_id TEXT REFERENCES photo_snapshots(id) ON DELETE SET NULL,
                bboxes_json TEXT NOT NULL DEFAULT '[]',
                pin_x REAL,
                pin_y REAL,
                crop_thumb_path TEXT,
                expiry_date TEXT,
                expiry_kind TEXT NOT NULL DEFAULT 'best_before',
                is_estimated INTEGER NOT NULL DEFAULT 0,
                attempt_count INTEGER NOT NULL DEFAULT 0,
                last_error TEXT,
                last_attempted_at TEXT,
                embedding BLOB,
                embedding_version TEXT,
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_items_name ON items(name);
            CREATE INDEX IF NOT EXISTS idx_items_room ON items(room_id);
            CREATE INDEX IF NOT EXISTS idx_items_furniture ON items(furniture_id);
            CREATE INDEX IF NOT EXISTS idx_items_compartment ON items(compartment_id);
            CREATE INDEX IF NOT EXISTS idx_items_expiry ON items(expiry_date);
            CREATE INDEX IF NOT EXISTS idx_items_estimated ON items(is_estimated);

            CREATE TABLE IF NOT EXISTS photo_annotations (
                id TEXT PRIMARY KEY,
                snapshot_id TEXT NOT NULL REFERENCES photo_snapshots(id) ON DELETE CASCADE,
                annotation_type TEXT NOT NULL DEFAULT 'zone_box',
                geometry_json TEXT NOT NULL DEFAULT '{}',
                label_text TEXT NOT NULL,
                search_norm TEXT NOT NULL DEFAULT '',
                color_hex TEXT NOT NULL DEFAULT '#f59e0b',
                embedding BLOB,
                embedding_version TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_annotations_snapshot ON photo_annotations(snapshot_id);

            CREATE TABLE IF NOT EXISTS api_usage (
                period TEXT PRIMARY KEY,
                service TEXT NOT NULL,
                count INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS commit_idempotency (
                key TEXT PRIMARY KEY,
                response_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
                item_id UNINDEXED,
                search_norm,
                tokenize='trigram'
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS annotations_fts USING fts5(
                annotation_id UNINDEXED,
                search_norm,
                tokenize='trigram'
            );
            """
        )
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION};")


def sync_item_fts(conn: sqlite3.Connection, item_id: str, search_norm: str) -> None:
    conn.execute("DELETE FROM items_fts WHERE item_id = ?", (item_id,))
    if search_norm:
        conn.execute("INSERT INTO items_fts (item_id, search_norm) VALUES (?, ?)", (item_id, search_norm))


def delete_item_fts(conn: sqlite3.Connection, item_id: str) -> None:
    conn.execute("DELETE FROM items_fts WHERE item_id = ?", (item_id,))


def sync_annotation_fts(conn: sqlite3.Connection, annotation_id: str, search_norm: str) -> None:
    conn.execute("DELETE FROM annotations_fts WHERE annotation_id = ?", (annotation_id,))
    if search_norm:
        conn.execute(
            "INSERT INTO annotations_fts (annotation_id, search_norm) VALUES (?, ?)",
            (annotation_id, search_norm),
        )


def delete_annotation_fts(conn: sqlite3.Connection, annotation_id: str) -> None:
    conn.execute("DELETE FROM annotations_fts WHERE annotation_id = ?", (annotation_id,))
