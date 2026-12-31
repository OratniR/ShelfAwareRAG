"""Fast hierarchical spatial resolver mapping natural-language Japanese locations to Room/Furniture/Compartment IDs."""

from __future__ import annotations

import sqlite3
import unicodedata
from dataclasses import dataclass

from shelf_aware.db.schema import parse_json_list


@dataclass(frozen=True)
class SpatialMatch:
    room_id: str | None = None
    furniture_id: str | None = None
    compartment_id: str | None = None
    matched_path: str = ""


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").lower().strip()


def resolve_location_text(conn: sqlite3.Connection, location_text: str) -> SpatialMatch:
    """Resolve a Japanese location phrase (e.g., 'リビングのテレビ台の右引き出し', '冷蔵庫') to spatial IDs.

    Executes locally in < 1ms without consuming LLM tokens or cloud quota.
    """
    loc = _norm(location_text)
    if not loc:
        return SpatialMatch()

    rooms = [dict(r) for r in conn.execute("SELECT id, name, aliases_json FROM rooms").fetchall()]
    furns = [dict(f) for f in conn.execute("SELECT id, room_id, name, aliases_json FROM furniture").fetchall()]
    comps = [dict(c) for c in conn.execute("SELECT id, furniture_id, name FROM compartments").fetchall()]

    # 1. Match room
    matched_room: dict | None = None
    best_room_len = 0
    for r in rooms:
        names = [r["name"], *parse_json_list(r.get("aliases_json"))]
        for nm in names:
            n = _norm(nm)
            if n and n in loc and len(n) > best_room_len:
                matched_room = r
                best_room_len = len(n)

    # 2. Match furniture (preferring furniture inside matched_room if any)
    matched_furn: dict | None = None
    best_furn_score = 0
    for f in furns:
        names = [f["name"], *parse_json_list(f.get("aliases_json"))]
        for nm in names:
            n = _norm(nm)
            if n and n in loc:
                bonus = 10 if (matched_room and f["room_id"] == matched_room["id"]) else 0
                score = len(n) + bonus
                if score > best_furn_score:
                    matched_furn = f
                    best_furn_score = score

    # Backfill room from furniture if room wasn't explicitly spoken (e.g. "冷蔵庫" -> Kitchen)
    if matched_furn and not matched_room:
        matched_room = next((r for r in rooms if r["id"] == matched_furn["room_id"]), None)

    # 3. Match compartment inside matched_furn
    matched_comp: dict | None = None
    if matched_furn:
        best_comp_len = 0
        for c in comps:
            if c["furniture_id"] != matched_furn["id"]:
                continue
            n = _norm(c["name"])
            if n and n in loc and len(n) > best_comp_len:
                matched_comp = c
                best_comp_len = len(n)

    parts = [p["name"] for p in (matched_room, matched_furn, matched_comp) if p is not None]
    return SpatialMatch(
        room_id=matched_room["id"] if matched_room else None,
        furniture_id=matched_furn["id"] if matched_furn else None,
        compartment_id=matched_comp["id"] if matched_comp else None,
        matched_path=" > ".join(parts) if parts else location_text.strip(),
    )
