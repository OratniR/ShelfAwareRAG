"""Hybrid visual & spatial search repository (1-2 char lexical + FTS5 trigram + ONNX vector RRF)."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from shelf_aware.constants import DATA_DIR, EXPIRY_USE_BY, JST, SIMILARITY_THRESHOLD
from shelf_aware.db.schema import normalize_search_text, parse_json_list
from shelf_aware.db.spatial_repo import SpatialRepository

if TYPE_CHECKING:
    from shelf_aware.ai.embedding_client import EmbeddingClient

RRF_K = 60.0


def _media_url(path_str: str | None) -> str | None:
    if not path_str:
        return None
    p = Path(path_str)
    try:
        rel = p.resolve().relative_to((DATA_DIR / "media").resolve())
        return f"/media/{rel.as_posix()}"
    except ValueError:
        if path_str.startswith("/media/"):
            return path_str
        return f"/media/{p.name}"


def _escape_fts5_query(q: str) -> str:
    cleaned = q.replace('"', '""').strip()
    return f'"{cleaned}"'


class HybridSearchRepository:
    def __init__(self, conn: sqlite3.Connection, embedding_client: "EmbeddingClient | None" = None):
        self.conn = conn
        self.embedding_client = embedding_client
        self.spatial = SpatialRepository(conn)

    def search(
        self,
        query: str = "",
        *,
        category: str | None = None,
        room_id: str | None = None,
        furniture_id: str | None = None,
        expiring_within_days: int | None = None,
        unplaced_only: bool = False,
        limit: int = 30,
        vector_threshold: float = SIMILARITY_THRESHOLD,
    ) -> list[dict[str, Any]]:
        """Execute hybrid lexical (1-2 char scan / FTS5 trigram) + dense vector RRF search."""
        q_norm = normalize_search_text(query)

        # Fetch candidate items with filter predicates
        where = ["1=1"]
        params: list[Any] = []
        if category:
            where.append("i.category = ?")
            params.append(category)
        if room_id:
            where.append("i.room_id = ?")
            params.append(room_id)
        if furniture_id:
            where.append("i.furniture_id = ?")
            params.append(furniture_id)
        if unplaced_only:
            where.append("(i.room_id IS NULL AND i.furniture_id IS NULL)")
        if expiring_within_days is not None:
            cutoff = (dt.datetime.now(JST).date() + dt.timedelta(days=expiring_within_days)).isoformat()
            where.append("(i.expiry_date IS NOT NULL AND i.expiry_date <= ?)")
            params.append(cutoff)

        rows = self.conn.execute(
            f"""
            SELECT i.*,
                   r.name AS room_name, r.floor_id AS floor_id,
                   f.name AS furniture_name, f.x_m AS furn_x_m, f.y_m AS furn_y_m,
                   f.width_m AS furn_width_m, f.depth_m AS furn_depth_m,
                   f.height_m AS furn_height_m, f.elevation_m AS furn_elevation_m,
                   c.name AS compartment_name, c.relative_z_ratio AS comp_z_ratio,
                   s.image_path AS snap_image_path, s.thumb_path AS snap_thumb_path
            FROM items i
            LEFT JOIN rooms r ON i.room_id = r.id
            LEFT JOIN furniture f ON i.furniture_id = f.id
            LEFT JOIN compartments c ON i.compartment_id = c.id
            LEFT JOIN photo_snapshots s ON i.snapshot_id = s.id
            WHERE {' AND '.join(where)}
            ORDER BY i.updated_at DESC
            """,
            params,
        ).fetchall()

        item_map: dict[str, dict[str, Any]] = {r["id"]: dict(r) for r in rows}

        # Empty query -> return filtered items sorted by urgency / recency
        if not q_norm:
            formatted = [self._format_item_hit(row, score=1.0, match_type="filter") for row in item_map.values()]
            return formatted[:limit]

        # 1. Lexical ranking (supports 1-2 char Japanese queries AND 3+ char FTS5 trigram)
        lex_ranks, exact_bonus = self._lexical_rank_items(q_norm, item_map)

        # 2. Dense vector ranking (ONNX multilingual-e5-small)
        vec_ranks: dict[str, int] = {}
        query_vec: np.ndarray | None = None
        if self.embedding_client is not None:
            try:
                query_vec = self.embedding_client.embed_query(query)
                vec_ranks = self._vector_rank_items(query_vec, item_map, threshold=vector_threshold)
            except Exception:
                query_vec = None

        # 3. Weighted Reciprocal Rank Fusion (RRF, k=60)
        candidate_ids = set(lex_ranks.keys()) | set(vec_ranks.keys())
        scored: list[tuple[float, str, str]] = []
        for iid in candidate_ids:
            score = 0.0
            if iid in lex_ranks:
                score += 1.0 / (RRF_K + lex_ranks[iid])
            if iid in vec_ranks:
                score += 1.0 / (RRF_K + vec_ranks[iid])
            score += exact_bonus.get(iid, 0.0)
            match_type = "hybrid" if (iid in lex_ranks and iid in vec_ranks) else ("lexical" if iid in lex_ranks else "semantic")
            scored.append((score, iid, match_type))

        scored.sort(key=lambda x: x[0], reverse=True)
        results = [
            self._format_item_hit(item_map[iid], score=round(sc, 5), match_type=mtype)
            for sc, iid, mtype in scored[:limit]
        ]

        # 4. Also search manual photo_annotations (e.g. handwritten labels on opaque boxes)
        if not category and expiring_within_days is None and not unplaced_only:
            ann_hits = self._search_annotations(q_norm, query_vec, room_id=room_id, furniture_id=furniture_id, threshold=vector_threshold)
            results.extend(ann_hits)
            results.sort(key=lambda r: r["score"], reverse=True)

        return results[:limit]

    def _lexical_rank_items(
        self, q_norm: str, item_map: dict[str, dict[str, Any]]
    ) -> tuple[dict[str, int], dict[str, float]]:
        scored_lex: list[tuple[float, str]] = []
        exact_bonus: dict[str, float] = {}

        if len(q_norm) <= 2:
            # F-06: SQLite FTS5 trigram skips < 3 chars; fast normalized scan over household inventory
            for iid, row in item_map.items():
                name_norm = normalize_search_text(row["name"])
                aliases_norm = [normalize_search_text(a) for a in parse_json_list(row.get("aliases_json"))]
                search_norm = row.get("search_norm") or normalize_search_text(row["name"], row.get("legacy_location"))

                if name_norm == q_norm:
                    scored_lex.append((1.0, iid))
                    exact_bonus[iid] = 0.05
                elif name_norm.startswith(q_norm):
                    scored_lex.append((0.85, iid))
                    exact_bonus[iid] = 0.02
                elif any(a == q_norm or q_norm in a for a in aliases_norm):
                    scored_lex.append((0.80, iid))
                    exact_bonus[iid] = 0.015
                elif q_norm in search_norm:
                    scored_lex.append((0.65, iid))
        else:
            # 3+ chars: FTS5 trigram + exact/prefix boost
            fts_ids: list[str] = []
            try:
                fts_rows = self.conn.execute(
                    "SELECT item_id, bm25(items_fts) AS rank FROM items_fts WHERE items_fts MATCH ? ORDER BY rank ASC LIMIT 100",
                    (_escape_fts5_query(q_norm),),
                ).fetchall()
                fts_ids = [r["item_id"] for r in fts_rows if r["item_id"] in item_map]
            except sqlite3.OperationalError:
                fts_ids = []

            for idx, iid in enumerate(fts_ids):
                scored_lex.append((1.0 / (idx + 1), iid))

            # Guarantee exact/prefix/substring matches even if tokenization splits awkwardly
            seen = set(fts_ids)
            for iid, row in item_map.items():
                name_norm = normalize_search_text(row["name"])
                if name_norm == q_norm:
                    exact_bonus[iid] = 0.05
                    if iid not in seen:
                        scored_lex.append((2.0, iid))
                elif name_norm.startswith(q_norm):
                    exact_bonus[iid] = 0.02
                    if iid not in seen:
                        scored_lex.append((1.5, iid))
                elif iid not in seen and q_norm in (row.get("search_norm") or ""):
                    scored_lex.append((0.5, iid))

        scored_lex.sort(key=lambda x: x[0], reverse=True)
        return ({iid: rank for rank, (_, iid) in enumerate(scored_lex, start=1)}, exact_bonus)

    def _vector_rank_items(
        self, query_vec: np.ndarray, item_map: dict[str, dict[str, Any]], threshold: float
    ) -> dict[str, int]:
        dim = query_vec.shape[0]
        ids: list[str] = []
        vecs: list[np.ndarray] = []
        for iid, row in item_map.items():
            blob = row.get("embedding")
            if not blob:
                continue
            arr = np.frombuffer(blob, dtype=np.float32)
            if arr.shape[0] == dim:
                ids.append(iid)
                vecs.append(arr)
        if not vecs:
            return {}

        mat = np.vstack(vecs)
        sims = mat @ query_vec
        ranked = [(float(sims[i]), ids[i]) for i in range(len(ids)) if float(sims[i]) >= threshold]
        ranked.sort(key=lambda x: x[0], reverse=True)
        return {iid: rank for rank, (_, iid) in enumerate(ranked, start=1)}

    def _search_annotations(
        self,
        q_norm: str,
        query_vec: np.ndarray | None,
        *,
        room_id: str | None,
        furniture_id: str | None,
        threshold: float,
    ) -> list[dict[str, Any]]:
        where = ["1=1"]
        params: list[Any] = []
        if room_id:
            where.append("s.room_id = ?")
            params.append(room_id)
        if furniture_id:
            where.append("s.furniture_id = ?")
            params.append(furniture_id)

        rows = self.conn.execute(
            f"""
            SELECT a.*, s.room_id, s.furniture_id, s.compartment_id,
                   s.image_path AS snap_image_path, s.thumb_path AS snap_thumb_path,
                   r.name AS room_name, r.floor_id AS floor_id,
                   f.name AS furniture_name, f.x_m AS furn_x_m, f.y_m AS furn_y_m,
                   c.name AS compartment_name, c.relative_z_ratio AS comp_z_ratio
            FROM photo_annotations a
            JOIN photo_snapshots s ON a.snapshot_id = s.id
            LEFT JOIN rooms r ON s.room_id = r.id
            LEFT JOIN furniture f ON s.furniture_id = f.id
            LEFT JOIN compartments c ON s.compartment_id = c.id
            WHERE {' AND '.join(where)}
            """,
            params,
        ).fetchall()

        hits: list[dict[str, Any]] = []
        for r in rows:
            rd = dict(r)
            s_norm = rd.get("search_norm") or normalize_search_text(rd["label_text"])
            lex_hit = q_norm in s_norm
            vec_sim = 0.0
            if query_vec is not None and rd.get("embedding"):
                arr = np.frombuffer(rd["embedding"], dtype=np.float32)
                if arr.shape[0] == query_vec.shape[0]:
                    vec_sim = float(arr @ query_vec)
            if not lex_hit and vec_sim < threshold:
                continue

            score = (1.0 / (RRF_K + 1) if lex_hit else 0.0) + (1.0 / (RRF_K + 2) if vec_sim >= threshold else 0.0)
            loc_parts = [p for p in (rd.get("room_name"), rd.get("furniture_name"), rd.get("compartment_name")) if p]
            geom = json.loads(rd.get("geometry_json") or "{}")
            hits.append(
                {
                    "result_type": "annotation",
                    "id": rd["id"],
                    "name": rd["label_text"],
                    "category": "annotation",
                    "quantity": 1,
                    "quantity_unit": "",
                    "location_path": " > ".join(loc_parts) if loc_parts else "写真メモ",
                    "room_id": rd.get("room_id"),
                    "furniture_id": rd.get("furniture_id"),
                    "compartment_id": rd.get("compartment_id"),
                    "floor_id": rd.get("floor_id"),
                    "snapshot_id": rd["snapshot_id"],
                    "snapshot_url": _media_url(rd.get("snap_image_path")),
                    "snapshot_thumb_url": _media_url(rd.get("snap_thumb_path")),
                    "crop_thumb_url": _media_url(rd.get("snap_thumb_path")),
                    "bboxes": [geom] if "xmin" in geom else [],
                    "pin_x": (geom["xmin"] + geom["xmax"]) / 2 if "xmin" in geom else None,
                    "pin_y": (geom["ymin"] + geom["ymax"]) / 2 if "ymin" in geom else None,
                    "comp_z_ratio": rd.get("comp_z_ratio"),
                    "expiry_date": None,
                    "expiry_kind": "unknown",
                    "is_urgent": False,
                    "score": round(score, 5),
                    "match_type": "annotation",
                }
            )
        return hits

    @staticmethod
    def _format_item_hit(row: dict[str, Any], score: float, match_type: str) -> dict[str, Any]:
        loc_parts = [p for p in (row.get("room_name"), row.get("furniture_name"), row.get("compartment_name")) if p]
        location_path = " > ".join(loc_parts) if loc_parts else (row.get("legacy_location") or "未配置")

        today = dt.datetime.now(JST).date()
        expiry_date = row.get("expiry_date")
        expiry_kind = row.get("expiry_kind") or "best_before"
        days_left: int | None = None
        is_urgent = False
        if expiry_date:
            try:
                days_left = (dt.date.fromisoformat(str(expiry_date)[:10]) - today).days
                threshold_days = 2 if expiry_kind == EXPIRY_USE_BY else 7
                is_urgent = days_left <= threshold_days
            except ValueError:
                pass

        return {
            "result_type": "item",
            "id": row["id"],
            "name": row["name"],
            "category": row.get("category") or "other",
            "aliases": parse_json_list(row.get("aliases_json")),
            "visual_desc": row.get("visual_desc") or "",
            "notes": row.get("notes") or "",
            "quantity": int(row.get("quantity") or 1),
            "quantity_unit": row.get("quantity_unit") or "",
            "location_path": location_path,
            "legacy_location": row.get("legacy_location") or "",
            "floor_id": row.get("floor_id"),
            "room_id": row.get("room_id"),
            "furniture_id": row.get("furniture_id"),
            "compartment_id": row.get("compartment_id"),
            "comp_z_ratio": row.get("comp_z_ratio"),
            "snapshot_id": row.get("snapshot_id"),
            "snapshot_url": _media_url(row.get("snap_image_path")),
            "snapshot_thumb_url": _media_url(row.get("snap_thumb_path")),
            "crop_thumb_url": _media_url(row.get("crop_thumb_path")),
            "bboxes": parse_json_list(row.get("bboxes_json")),
            "pin_x": row.get("pin_x"),
            "pin_y": row.get("pin_y"),
            "expiry_date": expiry_date,
            "expiry_kind": expiry_kind,
            "days_left": days_left,
            "is_urgent": is_urgent,
            "is_estimated": int(row.get("is_estimated") or 0),
            "attempt_count": int(row.get("attempt_count") or 0),
            "last_error": row.get("last_error"),
            "version": int(row.get("version") or 1),
            "created_at": row.get("created_at"),
            "updated_at": row.get("updated_at"),
            "score": score,
            "match_type": match_type,
        }
