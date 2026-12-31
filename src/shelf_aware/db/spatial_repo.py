"""Spatial hierarchy repository: Floors -> Rooms -> Furniture -> Compartments -> Snapshots & Annotations."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
import uuid
from typing import Any

from shelf_aware.constants import EXPIRY_USE_BY, JST
from shelf_aware.db.schema import (
    delete_annotation_fts,
    normalize_search_text,
    parse_json_list,
    sync_annotation_fts,
)

# Default compartment templates by furniture type (reduces manual setup on mobile)
DEFAULT_COMPARTMENTS: dict[str, list[tuple[str, float]]] = {
    "fridge": [
        ("冷凍室", 0.15),
        ("野菜室", 0.35),
        ("冷蔵室下段", 0.55),
        ("冷蔵室上段", 0.78),
        ("ドアポケット", 0.65),
    ],
    "shelf": [
        ("1段目（下）", 0.2),
        ("2段目（中）", 0.5),
        ("3段目（上）", 0.8),
    ],
    "drawer": [
        ("下段引き出し", 0.22),
        ("中段引き出し", 0.52),
        ("上段引き出し", 0.82),
    ],
    "closet": [
        ("下段", 0.25),
        ("中段・ハンガー", 0.55),
        ("枕棚（上段）", 0.85),
    ],
    "cabinet": [
        ("下段", 0.3),
        ("上段", 0.75),
    ],
    "desk": [
        ("天板", 0.75),
        ("引き出し", 0.5),
    ],
    "box": [
        ("ボックス内", 0.5),
    ],
}


def _now_iso() -> str:
    return dt.datetime.now(JST).isoformat()


class SpatialRepository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    # ------------------------------------------------------------------
    # Full Spatial Tree (with item counts & expiry alert badges)
    # ------------------------------------------------------------------

    def get_full_home_tree(self) -> dict[str, Any]:
        today = dt.datetime.now(JST).date()
        use_by_cutoff = (today + dt.timedelta(days=2)).isoformat()
        best_before_cutoff = (today + dt.timedelta(days=7)).isoformat()

        floors = [
            dict(r)
            for r in self.conn.execute("SELECT * FROM floors ORDER BY level_order ASC, created_at ASC").fetchall()
        ]
        rooms = [dict(r) for r in self.conn.execute("SELECT * FROM rooms ORDER BY created_at ASC").fetchall()]
        furniture_rows = [
            dict(r) for r in self.conn.execute("SELECT * FROM furniture ORDER BY created_at ASC").fetchall()
        ]
        comp_rows = [
            dict(r)
            for r in self.conn.execute(
                "SELECT * FROM compartments ORDER BY level_index ASC, created_at ASC"
            ).fetchall()
        ]

        # Aggregate item counts & urgent expiry counts per compartment / furniture / room
        item_stats_rows = self.conn.execute(
            """
            SELECT room_id, furniture_id, compartment_id,
                   COUNT(*) AS item_count,
                   SUM(
                       CASE
                           WHEN expiry_date IS NOT NULL AND expiry_kind = ? AND expiry_date <= ? THEN 1
                           WHEN expiry_date IS NOT NULL AND expiry_kind != ? AND expiry_date <= ? THEN 1
                           ELSE 0
                       END
                   ) AS urgent_count
            FROM items
            GROUP BY room_id, furniture_id, compartment_id
            """,
            (EXPIRY_USE_BY, use_by_cutoff, EXPIRY_USE_BY, best_before_cutoff),
        ).fetchall()

        comp_stats: dict[str, tuple[int, int]] = {}
        furn_stats: dict[str, list[int]] = {}
        room_stats: dict[str, list[int]] = {}
        unplaced_count = 0
        for row in item_stats_rows:
            ic = int(row["item_count"] or 0)
            uc = int(row["urgent_count"] or 0)
            cid, fid, rid = row["compartment_id"], row["furniture_id"], row["room_id"]
            if not rid and not fid and not cid:
                unplaced_count += ic
                continue
            if cid:
                prev = comp_stats.get(cid, (0, 0))
                comp_stats[cid] = (prev[0] + ic, prev[1] + uc)
            if fid:
                arr = furn_stats.setdefault(fid, [0, 0])
                arr[0] += ic
                arr[1] += uc
            if rid:
                arr = room_stats.setdefault(rid, [0, 0])
                arr[0] += ic
                arr[1] += uc

        # Latest snapshots per compartment/furniture
        snap_rows = self.conn.execute(
            "SELECT * FROM photo_snapshots WHERE is_latest = 1 ORDER BY captured_at DESC"
        ).fetchall()
        latest_snap_by_comp: dict[str, dict[str, Any]] = {}
        latest_snap_by_furn: dict[str, dict[str, Any]] = {}
        for s in snap_rows:
            sd = dict(s)
            if sd["compartment_id"] and sd["compartment_id"] not in latest_snap_by_comp:
                latest_snap_by_comp[sd["compartment_id"]] = sd
            if sd["furniture_id"] and sd["furniture_id"] not in latest_snap_by_furn:
                latest_snap_by_furn[sd["furniture_id"]] = sd

        comps_by_furn: dict[str, list[dict[str, Any]]] = {}
        for c in comp_rows:
            ic, uc = comp_stats.get(c["id"], (0, 0))
            c["item_count"] = ic
            c["urgent_count"] = uc
            c["latest_snapshot"] = latest_snap_by_comp.get(c["id"])
            comps_by_furn.setdefault(c["furniture_id"], []).append(c)

        furn_by_room: dict[str, list[dict[str, Any]]] = {}
        for f in furniture_rows:
            f["aliases"] = parse_json_list(f.pop("aliases_json", "[]"))
            ic, uc = furn_stats.get(f["id"], [0, 0])
            f["item_count"] = ic
            f["urgent_count"] = uc
            f["compartments"] = comps_by_furn.get(f["id"], [])
            f["latest_snapshot"] = latest_snap_by_furn.get(f["id"])
            furn_by_room.setdefault(f["room_id"], []).append(f)

        rooms_by_floor: dict[str, list[dict[str, Any]]] = {}
        for r in rooms:
            r["aliases"] = parse_json_list(r.pop("aliases_json", "[]"))
            r["polygon"] = parse_json_list(r.pop("polygon_json", "[]"))
            ic, uc = room_stats.get(r["id"], [0, 0])
            r["item_count"] = ic
            r["urgent_count"] = uc
            r["furniture"] = furn_by_room.get(r["id"], [])
            rooms_by_floor.setdefault(r["floor_id"], []).append(r)

        for fl in floors:
            fl["rooms"] = rooms_by_floor.get(fl["id"], [])

        return {"floors": floors, "unplaced_item_count": unplaced_count}

    # ------------------------------------------------------------------
    # Floor Operations
    # ------------------------------------------------------------------

    def create_floor(self, name: str, level_order: int = 1, width_m: float = 10.0, depth_m: float = 8.0) -> dict:
        fid = f"floor-{uuid.uuid4().hex[:8]}"
        now = _now_iso()
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO floors (id, name, level_order, width_m, depth_m, px_per_meter, version, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 100.0, 1, ?, ?)
                """,
                (fid, name, level_order, width_m, depth_m, now, now),
            )
        return dict(self.conn.execute("SELECT * FROM floors WHERE id = ?", (fid,)).fetchone())

    def update_floor_metadata(
        self,
        floor_id: str,
        *,
        name: str | None = None,
        floorplan_image_path: str | None = None,
        width_m: float | None = None,
        depth_m: float | None = None,
        px_per_meter: float | None = None,
    ) -> dict | None:
        existing = self.conn.execute("SELECT * FROM floors WHERE id = ?", (floor_id,)).fetchone()
        if not existing:
            return None
        row = dict(existing)
        now = _now_iso()
        with self.conn:
            self.conn.execute(
                """
                UPDATE floors
                SET name = ?, floorplan_image_path = ?, width_m = ?, depth_m = ?,
                    px_per_meter = ?, version = version + 1, updated_at = ?
                WHERE id = ?
                """,
                (
                    name if name is not None else row["name"],
                    floorplan_image_path if floorplan_image_path is not None else row["floorplan_image_path"],
                    width_m if width_m is not None else row["width_m"],
                    depth_m if depth_m is not None else row["depth_m"],
                    px_per_meter if px_per_meter is not None else row["px_per_meter"],
                    now,
                    floor_id,
                ),
            )
        return dict(self.conn.execute("SELECT * FROM floors WHERE id = ?", (floor_id,)).fetchone())

    def save_floor_layout(
        self,
        floor_id: str,
        rooms_payload: list[dict[str, Any]],
        expected_version: int | None = None,
        width_m: float | None = None,
        depth_m: float | None = None,
        px_per_meter: float | None = None,
    ) -> tuple[bool, dict[str, Any]]:
        """Atomically save edited 2D rooms & furniture for a floor with optimistic locking."""
        floor = self.conn.execute("SELECT * FROM floors WHERE id = ?", (floor_id,)).fetchone()
        if not floor:
            return False, {"error": "floor_not_found"}
        if expected_version is not None and int(floor["version"]) != expected_version:
            return False, {"error": "version_conflict", "current_version": int(floor["version"])}

        now = _now_iso()
        kept_room_ids: set[str] = set()
        kept_furn_ids: set[str] = set()

        with self.conn:
            self.conn.execute(
                """
                UPDATE floors
                SET width_m = ?, depth_m = ?, px_per_meter = ?, version = version + 1, updated_at = ?
                WHERE id = ?
                """,
                (
                    width_m if width_m is not None else floor["width_m"],
                    depth_m if depth_m is not None else floor["depth_m"],
                    px_per_meter if px_per_meter is not None else floor["px_per_meter"],
                    now,
                    floor_id,
                ),
            )

            for r in rooms_payload:
                rid = r.get("id") or f"room-{uuid.uuid4().hex[:8]}"
                kept_room_ids.add(rid)
                aliases_json = json.dumps(r.get("aliases") or [], ensure_ascii=False)
                polygon_json = json.dumps(r.get("polygon") or [], ensure_ascii=False)

                exists_r = self.conn.execute("SELECT 1 FROM rooms WHERE id = ?", (rid,)).fetchone()
                if exists_r:
                    self.conn.execute(
                        """
                        UPDATE rooms
                        SET name = ?, room_type = ?, aliases_json = ?, polygon_json = ?,
                            wall_height_m = ?, color_hex = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            r["name"],
                            r.get("room_type", "other"),
                            aliases_json,
                            polygon_json,
                            float(r.get("wall_height_m", 2.4)),
                            r.get("color_hex", "#e2e8f0"),
                            now,
                            rid,
                        ),
                    )
                else:
                    self.conn.execute(
                        """
                        INSERT INTO rooms (
                            id, floor_id, name, room_type, aliases_json, polygon_json,
                            wall_height_m, color_hex, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            rid,
                            floor_id,
                            r["name"],
                            r.get("room_type", "other"),
                            aliases_json,
                            polygon_json,
                            float(r.get("wall_height_m", 2.4)),
                            r.get("color_hex", "#e2e8f0"),
                            now,
                            now,
                        ),
                    )

                for f in r.get("furniture") or []:
                    fid = f.get("id") or f"furn-{uuid.uuid4().hex[:8]}"
                    kept_furn_ids.add(fid)
                    f_aliases = json.dumps(f.get("aliases") or [], ensure_ascii=False)
                    ftype = f.get("furniture_type", "shelf")
                    exists_f = self.conn.execute("SELECT 1 FROM furniture WHERE id = ?", (fid,)).fetchone()
                    if exists_f:
                        self.conn.execute(
                            """
                            UPDATE furniture
                            SET room_id = ?, name = ?, furniture_type = ?, aliases_json = ?,
                                x_m = ?, y_m = ?, width_m = ?, depth_m = ?, height_m = ?,
                                elevation_m = ?, rotation_deg = ?, color_hex = ?, updated_at = ?
                            WHERE id = ?
                            """,
                            (
                                rid,
                                f["name"],
                                ftype,
                                f_aliases,
                                float(f.get("x_m", 1.0)),
                                float(f.get("y_m", 1.0)),
                                float(f.get("width_m", 0.8)),
                                float(f.get("depth_m", 0.4)),
                                float(f.get("height_m", 1.2)),
                                float(f.get("elevation_m", 0.0)),
                                float(f.get("rotation_deg", 0.0)),
                                f.get("color_hex", "#94a3b8"),
                                now,
                                fid,
                            ),
                        )
                        if "compartments" in f and isinstance(f["compartments"], list):
                            self._sync_compartments(fid, f["compartments"], now)
                    else:
                        self.conn.execute(
                            """
                            INSERT INTO furniture (
                                id, room_id, name, furniture_type, aliases_json,
                                x_m, y_m, width_m, depth_m, height_m, elevation_m,
                                rotation_deg, color_hex, created_at, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                fid,
                                rid,
                                f["name"],
                                ftype,
                                f_aliases,
                                float(f.get("x_m", 1.0)),
                                float(f.get("y_m", 1.0)),
                                float(f.get("width_m", 0.8)),
                                float(f.get("depth_m", 0.4)),
                                float(f.get("height_m", 1.2)),
                                float(f.get("elevation_m", 0.0)),
                                float(f.get("rotation_deg", 0.0)),
                                f.get("color_hex", "#94a3b8"),
                                now,
                                now,
                            ),
                        )
                        # Auto-create default compartments if none provided
                        comps = f.get("compartments") or []
                        if comps:
                            for idx, c in enumerate(comps):
                                cid = c.get("id") or f"comp-{uuid.uuid4().hex[:8]}"
                                self.conn.execute(
                                    """
                                    INSERT INTO compartments (id, furniture_id, name, level_index, relative_z_ratio, created_at, updated_at)
                                    VALUES (?, ?, ?, ?, ?, ?, ?)
                                    """,
                                    (
                                        cid,
                                        fid,
                                        c["name"],
                                        int(c.get("level_index", idx)),
                                        float(c.get("relative_z_ratio", 0.5)),
                                        now,
                                        now,
                                    ),
                                )
                        else:
                            self._insert_default_compartments(fid, ftype, now)

            # Remove deleted furniture / rooms on this floor
            existing_rooms = [
                row[0] for row in self.conn.execute("SELECT id FROM rooms WHERE floor_id = ?", (floor_id,)).fetchall()
            ]
            for old_rid in existing_rooms:
                if old_rid not in kept_room_ids:
                    self.conn.execute("DELETE FROM rooms WHERE id = ?", (old_rid,))
                else:
                    old_furns = [
                        row[0]
                        for row in self.conn.execute("SELECT id FROM furniture WHERE room_id = ?", (old_rid,)).fetchall()
                    ]
                    for old_fid in old_furns:
                        if old_fid not in kept_furn_ids:
                            self.conn.execute("DELETE FROM furniture WHERE id = ?", (old_fid,))

        return True, self.get_full_home_tree()

    def _sync_compartments(self, furniture_id: str, comps: list[dict[str, Any]], now: str) -> None:
        kept_ids: set[str] = set()
        total = max(1, len(comps))
        for idx, c in enumerate(comps):
            cid = c.get("id") or f"comp-{uuid.uuid4().hex[:8]}"
            kept_ids.add(cid)
            cname = str(c.get("name") or f"{idx + 1}段目").strip() or f"{idx + 1}段目"
            level_index = int(c.get("level_index", idx))
            z_ratio = float(c.get("relative_z_ratio", round((idx + 0.5) / total, 3)))
            exists_c = self.conn.execute("SELECT 1 FROM compartments WHERE id = ?", (cid,)).fetchone()
            if exists_c:
                self.conn.execute(
                    """
                    UPDATE compartments
                    SET furniture_id = ?, name = ?, level_index = ?, relative_z_ratio = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (furniture_id, cname, level_index, z_ratio, now, cid),
                )
            else:
                self.conn.execute(
                    """
                    INSERT INTO compartments (id, furniture_id, name, level_index, relative_z_ratio, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (cid, furniture_id, cname, level_index, z_ratio, now, now),
                )

        existing = [
            row[0]
            for row in self.conn.execute("SELECT id FROM compartments WHERE furniture_id = ?", (furniture_id,)).fetchall()
        ]
        for old_cid in existing:
            if old_cid not in kept_ids:
                self.conn.execute("DELETE FROM compartments WHERE id = ?", (old_cid,))

    def _insert_default_compartments(self, furniture_id: str, furniture_type: str, now: str) -> None:
        templates = DEFAULT_COMPARTMENTS.get(furniture_type, DEFAULT_COMPARTMENTS["shelf"])
        for idx, (cname, z_ratio) in enumerate(templates):
            cid = f"comp-{uuid.uuid4().hex[:8]}"
            self.conn.execute(
                """
                INSERT INTO compartments (id, furniture_id, name, level_index, relative_z_ratio, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (cid, furniture_id, cname, idx, z_ratio, now, now),
            )

    # ------------------------------------------------------------------
    # Room / Furniture / Compartment Individual CRUD
    # ------------------------------------------------------------------

    def create_room(
        self,
        floor_id: str,
        name: str,
        room_type: str = "other",
        polygon: list[list[float]] | None = None,
        aliases: list[str] | None = None,
        wall_height_m: float = 2.4,
        color_hex: str = "#e2e8f0",
    ) -> dict[str, Any]:
        rid = f"room-{uuid.uuid4().hex[:8]}"
        now = _now_iso()
        poly = polygon or [[0.0, 0.0], [4.0, 0.0], [4.0, 3.0], [0.0, 3.0]]
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO rooms (
                    id, floor_id, name, room_type, aliases_json, polygon_json,
                    wall_height_m, color_hex, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rid,
                    floor_id,
                    name,
                    room_type,
                    json.dumps(aliases or [], ensure_ascii=False),
                    json.dumps(poly),
                    wall_height_m,
                    color_hex,
                    now,
                    now,
                ),
            )
        row = dict(self.conn.execute("SELECT * FROM rooms WHERE id = ?", (rid,)).fetchone())
        row["aliases"] = parse_json_list(row.pop("aliases_json"))
        row["polygon"] = parse_json_list(row.pop("polygon_json"))
        return row

    def create_furniture(
        self,
        room_id: str,
        name: str,
        furniture_type: str = "shelf",
        x_m: float = 1.0,
        y_m: float = 1.0,
        width_m: float = 0.8,
        depth_m: float = 0.4,
        height_m: float = 1.2,
        elevation_m: float = 0.0,
        rotation_deg: float = 0.0,
        color_hex: str = "#94a3b8",
        aliases: list[str] | None = None,
        shelf_count: int | None = None,
    ) -> dict[str, Any]:
        fid = f"furn-{uuid.uuid4().hex[:8]}"
        now = _now_iso()
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO furniture (
                    id, room_id, name, furniture_type, aliases_json,
                    x_m, y_m, width_m, depth_m, height_m, elevation_m,
                    rotation_deg, color_hex, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fid,
                    room_id,
                    name,
                    furniture_type,
                    json.dumps(aliases or [], ensure_ascii=False),
                    x_m,
                    y_m,
                    width_m,
                    depth_m,
                    height_m,
                    elevation_m,
                    rotation_deg,
                    color_hex,
                    now,
                    now,
                ),
            )
            if shelf_count and shelf_count > 0:
                for i in range(shelf_count):
                    cid = f"comp-{uuid.uuid4().hex[:8]}"
                    z_ratio = round((i + 0.5) / shelf_count, 3)
                    self.conn.execute(
                        """
                        INSERT INTO compartments (id, furniture_id, name, level_index, relative_z_ratio, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (cid, fid, f"{i + 1}段目", i, z_ratio, now, now),
                    )
            else:
                self._insert_default_compartments(fid, furniture_type, now)

        row = dict(self.conn.execute("SELECT * FROM furniture WHERE id = ?", (fid,)).fetchone())
        row["aliases"] = parse_json_list(row.pop("aliases_json"))
        row["compartments"] = [
            dict(c)
            for c in self.conn.execute(
                "SELECT * FROM compartments WHERE furniture_id = ? ORDER BY level_index ASC", (fid,)
            ).fetchall()
        ]
        return row

    def create_compartment(
        self, furniture_id: str, name: str, level_index: int = 0, relative_z_ratio: float = 0.5
    ) -> dict[str, Any]:
        cid = f"comp-{uuid.uuid4().hex[:8]}"
        now = _now_iso()
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO compartments (id, furniture_id, name, level_index, relative_z_ratio, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (cid, furniture_id, name, level_index, relative_z_ratio, now, now),
            )
        return dict(self.conn.execute("SELECT * FROM compartments WHERE id = ?", (cid,)).fetchone())

    def delete_floor(self, floor_id: str) -> tuple[bool, str]:
        count = self.conn.execute("SELECT COUNT(*) FROM floors").fetchone()[0]
        if count <= 1:
            return False, "cannot_delete_last_floor"
        with self.conn:
            cur = self.conn.execute("DELETE FROM floors WHERE id = ?", (floor_id,))
            return (True, "deleted") if cur.rowcount > 0 else (False, "not_found")

    def update_room(self, room_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM rooms WHERE id = ?", (room_id,)).fetchone()
        if not row:
            return None
        cur = dict(row)
        now = _now_iso()
        with self.conn:
            self.conn.execute(
                """
                UPDATE rooms
                SET name = ?, room_type = ?, aliases_json = ?, polygon_json = ?,
                    wall_height_m = ?, color_hex = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    str(updates.get("name", cur["name"])).strip() or cur["name"],
                    updates.get("room_type", cur["room_type"]),
                    json.dumps(updates["aliases"], ensure_ascii=False)
                    if "aliases" in updates
                    else cur["aliases_json"],
                    json.dumps(updates["polygon"]) if "polygon" in updates else cur["polygon_json"],
                    float(updates.get("wall_height_m", cur["wall_height_m"])),
                    updates.get("color_hex", cur["color_hex"]),
                    now,
                    room_id,
                ),
            )
        out = dict(self.conn.execute("SELECT * FROM rooms WHERE id = ?", (room_id,)).fetchone())
        out["aliases"] = parse_json_list(out.pop("aliases_json"))
        out["polygon"] = parse_json_list(out.pop("polygon_json"))
        return out

    def delete_room(self, room_id: str) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM rooms WHERE id = ?", (room_id,))
            return cur.rowcount > 0

    def update_furniture(self, furniture_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM furniture WHERE id = ?", (furniture_id,)).fetchone()
        if not row:
            return None
        cur = dict(row)
        now = _now_iso()
        with self.conn:
            self.conn.execute(
                """
                UPDATE furniture
                SET room_id = ?, name = ?, furniture_type = ?, aliases_json = ?,
                    x_m = ?, y_m = ?, width_m = ?, depth_m = ?, height_m = ?,
                    elevation_m = ?, rotation_deg = ?, color_hex = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    updates.get("room_id", cur["room_id"]),
                    str(updates.get("name", cur["name"])).strip() or cur["name"],
                    updates.get("furniture_type", cur["furniture_type"]),
                    json.dumps(updates["aliases"], ensure_ascii=False)
                    if "aliases" in updates
                    else cur["aliases_json"],
                    float(updates.get("x_m", cur["x_m"])),
                    float(updates.get("y_m", cur["y_m"])),
                    float(updates.get("width_m", cur["width_m"])),
                    float(updates.get("depth_m", cur["depth_m"])),
                    float(updates.get("height_m", cur["height_m"])),
                    float(updates.get("elevation_m", cur["elevation_m"])),
                    float(updates.get("rotation_deg", cur["rotation_deg"])),
                    updates.get("color_hex", cur["color_hex"]),
                    now,
                    furniture_id,
                ),
            )
        out = dict(self.conn.execute("SELECT * FROM furniture WHERE id = ?", (furniture_id,)).fetchone())
        out["aliases"] = parse_json_list(out.pop("aliases_json"))
        return out

    def delete_furniture(self, furniture_id: str) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM furniture WHERE id = ?", (furniture_id,))
            return cur.rowcount > 0

    def update_compartment(self, compartment_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM compartments WHERE id = ?", (compartment_id,)).fetchone()
        if not row:
            return None
        cur = dict(row)
        now = _now_iso()
        with self.conn:
            self.conn.execute(
                """
                UPDATE compartments
                SET name = ?, level_index = ?, relative_z_ratio = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    str(updates.get("name", cur["name"])).strip() or cur["name"],
                    int(updates.get("level_index", cur["level_index"])),
                    float(updates.get("relative_z_ratio", cur["relative_z_ratio"])),
                    now,
                    compartment_id,
                ),
            )
        return dict(self.conn.execute("SELECT * FROM compartments WHERE id = ?", (compartment_id,)).fetchone())

    def delete_compartment(self, compartment_id: str) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM compartments WHERE id = ?", (compartment_id,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Photo Snapshots & Manual Annotations
    # ------------------------------------------------------------------

    def create_snapshot(
        self,
        *,
        snapshot_id: str,
        image_path: str,
        vlm_image_path: str,
        thumb_path: str,
        orig_width_px: int,
        orig_height_px: int,
        room_id: str | None = None,
        furniture_id: str | None = None,
        compartment_id: str | None = None,
        is_cloud_analyzed: bool = False,
    ) -> dict[str, Any]:
        now = _now_iso()
        with self.conn:
            if compartment_id:
                self.conn.execute(
                    "UPDATE photo_snapshots SET is_latest = 0 WHERE compartment_id = ?",
                    (compartment_id,),
                )
            elif furniture_id:
                self.conn.execute(
                    "UPDATE photo_snapshots SET is_latest = 0 WHERE furniture_id = ? AND compartment_id IS NULL",
                    (furniture_id,),
                )
            self.conn.execute(
                """
                INSERT INTO photo_snapshots (
                    id, room_id, furniture_id, compartment_id,
                    image_path, vlm_image_path, thumb_path,
                    orig_width_px, orig_height_px, is_cloud_analyzed, is_latest, captured_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    snapshot_id,
                    room_id,
                    furniture_id,
                    compartment_id,
                    image_path,
                    vlm_image_path,
                    thumb_path,
                    orig_width_px,
                    orig_height_px,
                    1 if is_cloud_analyzed else 0,
                    now,
                ),
            )
        return dict(self.conn.execute("SELECT * FROM photo_snapshots WHERE id = ?", (snapshot_id,)).fetchone())

    def get_snapshot(self, snapshot_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM photo_snapshots WHERE id = ?", (snapshot_id,)).fetchone()
        return dict(row) if row else None

    def update_snapshot_location(
        self,
        snapshot_id: str,
        room_id: str | None,
        furniture_id: str | None,
        compartment_id: str | None,
    ) -> None:
        with self.conn:
            if compartment_id:
                self.conn.execute(
                    "UPDATE photo_snapshots SET is_latest = 0 WHERE compartment_id = ? AND id != ?",
                    (compartment_id, snapshot_id),
                )
            self.conn.execute(
                """
                UPDATE photo_snapshots
                SET room_id = ?, furniture_id = ?, compartment_id = ?, is_latest = 1
                WHERE id = ?
                """,
                (room_id, furniture_id, compartment_id, snapshot_id),
            )

    def add_annotation(
        self,
        snapshot_id: str,
        label_text: str,
        geometry: dict[str, Any],
        annotation_type: str = "zone_box",
        color_hex: str = "#f59e0b",
        embedding: bytes | None = None,
        embedding_version: str | None = None,
    ) -> dict[str, Any]:
        aid = f"ann-{uuid.uuid4().hex[:8]}"
        now = _now_iso()
        search_norm = normalize_search_text(label_text)
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO photo_annotations (
                    id, snapshot_id, annotation_type, geometry_json, label_text,
                    search_norm, color_hex, embedding, embedding_version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    aid,
                    snapshot_id,
                    annotation_type,
                    json.dumps(geometry, ensure_ascii=False),
                    label_text,
                    search_norm,
                    color_hex,
                    embedding,
                    embedding_version,
                    now,
                    now,
                ),
            )
            sync_annotation_fts(self.conn, aid, search_norm)
        row = dict(self.conn.execute("SELECT * FROM photo_annotations WHERE id = ?", (aid,)).fetchone())
        row["geometry"] = json.loads(row.pop("geometry_json"))
        row.pop("embedding", None)
        return row

    def list_annotations(self, snapshot_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT id, snapshot_id, annotation_type, geometry_json, label_text, color_hex, created_at, updated_at "
            "FROM photo_annotations WHERE snapshot_id = ? ORDER BY created_at ASC",
            (snapshot_id,),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["geometry"] = json.loads(d.pop("geometry_json"))
            out.append(d)
        return out

    def delete_annotation(self, annotation_id: str) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM photo_annotations WHERE id = ?", (annotation_id,))
            delete_annotation_fts(self.conn, annotation_id)
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Async Analysis Jobs (with SHA-256 10-minute dedup)
    # ------------------------------------------------------------------

    def find_recent_job(self, job_type: str, content_sha256: str, within_minutes: int = 10) -> dict[str, Any] | None:
        cutoff = (dt.datetime.now(JST) - dt.timedelta(minutes=within_minutes)).isoformat()
        row = self.conn.execute(
            """
            SELECT * FROM analysis_jobs
            WHERE job_type = ? AND content_sha256 = ? AND created_at >= ?
              AND status IN ('queued', 'running', 'succeeded')
            ORDER BY created_at DESC LIMIT 1
            """,
            (job_type, content_sha256, cutoff),
        ).fetchone()
        return dict(row) if row else None

    def create_job(
        self,
        job_type: str,
        content_sha256: str,
        snapshot_id: str | None = None,
        floor_id: str | None = None,
    ) -> dict[str, Any]:
        jid = f"job-{uuid.uuid4().hex[:10]}"
        now = _now_iso()
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO analysis_jobs (id, job_type, content_sha256, status, snapshot_id, floor_id, created_at)
                VALUES (?, ?, ?, 'queued', ?, ?, ?)
                """,
                (jid, job_type, content_sha256, snapshot_id, floor_id, now),
            )
        return dict(self.conn.execute("SELECT * FROM analysis_jobs WHERE id = ?", (jid,)).fetchone())

    def update_job(
        self,
        job_id: str,
        status: str,
        result: dict[str, Any] | None = None,
        error_detail: str | None = None,
    ) -> None:
        finished = _now_iso() if status in ("succeeded", "failed") else None
        with self.conn:
            self.conn.execute(
                """
                UPDATE analysis_jobs
                SET status = ?, result_json = ?, error_detail = ?, finished_at = COALESCE(?, finished_at)
                WHERE id = ?
                """,
                (
                    status,
                    json.dumps(result, ensure_ascii=False) if result is not None else None,
                    error_detail,
                    finished,
                    job_id,
                ),
            )

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM analysis_jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["result"] = json.loads(d["result_json"]) if d.get("result_json") else None
        return d

    # ------------------------------------------------------------------
    # Spatial Path Helper
    # ------------------------------------------------------------------

    def build_location_path(
        self,
        room_id: str | None,
        furniture_id: str | None,
        compartment_id: str | None,
        legacy_location: str = "",
    ) -> str:
        parts: list[str] = []
        if room_id:
            r = self.conn.execute("SELECT name FROM rooms WHERE id = ?", (room_id,)).fetchone()
            if r:
                parts.append(r["name"])
        if furniture_id:
            f = self.conn.execute("SELECT name FROM furniture WHERE id = ?", (furniture_id,)).fetchone()
            if f:
                parts.append(f["name"])
        if compartment_id:
            c = self.conn.execute("SELECT name FROM compartments WHERE id = ?", (compartment_id,)).fetchone()
            if c:
                parts.append(c["name"])
        if parts:
            return " > ".join(parts)
        return legacy_location or "未配置"
