"""Structured VLM vision tasks: floorplan parsing, storage photo detection, and photo search."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from shelf_aware.ai.vlm_client import VLMClient
from shelf_aware.constants import EXPIRY_BEST_BEFORE, EXPIRY_UNKNOWN, EXPIRY_USE_BY, JST
from shelf_aware.media.processor import normalize_bbox, normalize_ocr_date

# ---------------------------------------------------------------------------
# 1. Floor Plan Extraction Schema & Task
# ---------------------------------------------------------------------------


class ExtractedRoom(BaseModel):
    name: str
    room_type: str = "other"
    polygon: list[list[float]] = Field(default_factory=list)  # [[x, y], ...] normalized 0..1000 or 0..1
    tatami_count: float | None = None


class ExtractedFixture(BaseModel):
    name: str
    furniture_type: str = "shelf"
    bbox: dict[str, float] | list[float] | None = None
    room_name: str | None = None


class FloorPlanExtractionResult(BaseModel):
    estimated_width_m: float = 10.0
    estimated_depth_m: float = 8.0
    rooms: list[ExtractedRoom] = Field(default_factory=list)
    fixtures: list[ExtractedFixture] = Field(default_factory=list)


FLOORPLAN_PROMPT = """あなたは日本の住宅間取り図を解析する空間認識AIです。
アップロードされた間取り図画像から、各部屋と主要な造作設備（キッチン、クローゼット、押し入れ、洗面台等）を抽出し、
以下のJSON形式 *のみ* で出力してください。説明文やMarkdownコードフェンスは不要です。

座標ルール:
- すべての座標は画像左上を (0, 0)、右下を (1000, 1000) とする整数座標 (0〜1000) で出力してください。
- 部屋の polygon は時計回りの頂点座標 [[x1, y1], [x2, y2], ...] としてください。
- 設備の bbox は必ず名前付きキー {"xmin": 0-1000, "ymin": 0-1000, "xmax": 0-1000, "ymax": 0-1000} で出力してください。
- 帖数表記（例: 6帖, 12畳）やドア幅（約0.8m）から建物全体の幅(estimated_width_m)と奥行(estimated_depth_m)をメートルで推定してください。

出力JSONスキーマ:
{
  "estimated_width_m": 9.5,
  "estimated_depth_m": 7.2,
  "rooms": [
    {"name": "LDK", "room_type": "living", "polygon": [[100,100],[600,100],[600,550],[100,550]], "tatami_count": 12.0}
  ],
  "fixtures": [
    {"name": "クローゼット", "furniture_type": "closet", "bbox": {"xmin": 620, "ymin": 100, "xmax": 750, "ymax": 220}, "room_name": "洋室"}
  ]
}
"""


def _normalize_polygon(poly: list[list[float]], width_m: float, depth_m: float) -> list[list[float]]:
    if not poly or len(poly) < 3:
        return [[0.5, 0.5], [3.5, 0.5], [3.5, 3.0], [0.5, 3.0]]
    max_v = max(max(abs(p[0]), abs(p[1])) for p in poly if len(p) >= 2)
    scale = 1.0 if max_v <= 1.001 else 1000.0
    out: list[list[float]] = []
    for p in poly:
        if len(p) < 2:
            continue
        nx = max(0.0, min(1.0, float(p[0]) / scale))
        ny = max(0.0, min(1.0, float(p[1]) / scale))
        out.append([round(nx * width_m, 2), round(ny * depth_m, 2)])
    return out


def parse_floorplan_image(
    vlm_client: VLMClient,
    vlm_image_path: Path,
    ref_width: int,
    ref_height: int,
    hint: str = "",
) -> dict[str, Any]:
    prompt = FLOORPLAN_PROMPT
    if hint.strip():
        prompt = f"{prompt}\nユーザー補足ヒント: {hint.strip()}"

    parsed, model_id = vlm_client.generate_structured(
        prompt=prompt,
        image_path=vlm_image_path,
        schema=FloorPlanExtractionResult,
        max_tokens=2048,
    )
    width_m = max(3.0, min(30.0, float(parsed.estimated_width_m or 10.0)))
    depth_m = max(3.0, min(30.0, float(parsed.estimated_depth_m or 8.0)))

    rooms_out: list[dict[str, Any]] = []
    room_colors = ["#dbeafe", "#fef3c7", "#dcfce7", "#f3e8ff", "#fce7f3", "#e2e8f0"]
    for idx, r in enumerate(parsed.rooms):
        rooms_out.append(
            {
                "name": r.name.strip() or f"部屋{idx + 1}",
                "room_type": r.room_type,
                "polygon": _normalize_polygon(r.polygon, width_m, depth_m),
                "tatami_count": r.tatami_count,
                "wall_height_m": 2.4,
                "color_hex": room_colors[idx % len(room_colors)],
                "furniture": [],
            }
        )

    # Map extracted fixtures into matching rooms
    for fx in parsed.fixtures:
        nb = normalize_bbox(fx.bbox, ref_width=ref_width, ref_height=ref_height)
        if not nb:
            continue
        cx = round(((nb["xmin"] + nb["xmax"]) / 2.0) * width_m, 2)
        cy = round(((nb["ymin"] + nb["ymax"]) / 2.0) * depth_m, 2)
        fw = max(0.3, round((nb["xmax"] - nb["xmin"]) * width_m, 2))
        fd = max(0.3, round((nb["ymax"] - nb["ymin"]) * depth_m, 2))

        target_room = next((rm for rm in rooms_out if fx.room_name and fx.room_name in rm["name"]), None)
        if target_room is None and rooms_out:
            target_room = rooms_out[0]
        if target_room is not None:
            target_room["furniture"].append(
                {
                    "name": fx.name.strip() or "収納",
                    "furniture_type": fx.furniture_type or "shelf",
                    "x_m": cx,
                    "y_m": cy,
                    "width_m": fw,
                    "depth_m": fd,
                    "height_m": 1.8 if fx.furniture_type in ("closet", "fridge") else 0.9,
                    "elevation_m": 0.0,
                    "rotation_deg": 0.0,
                }
            )

    return {
        "model_used": model_id,
        "estimated_width_m": width_m,
        "estimated_depth_m": depth_m,
        "rooms": rooms_out,
    }


# ---------------------------------------------------------------------------
# 2. Storage Photo Multi-Item Detection & OCR Task
# ---------------------------------------------------------------------------


class DetectedItemRaw(BaseModel):
    name: str
    category: str = "other"
    aliases: list[str] = Field(default_factory=list)
    visual_desc: str = ""
    bbox: dict[str, float] | list[float] | None = None
    is_food: bool = False
    printed_expiry_raw: str | None = None
    expiry_kind: str = EXPIRY_UNKNOWN  # best_before | use_by | unknown
    quantity_hint: int = 1


class StoragePhotoAnalysisRaw(BaseModel):
    matched_room_id: str | None = None
    matched_furniture_id: str | None = None
    matched_compartment_id: str | None = None
    suggested_location_label: str = ""
    detected_items: list[DetectedItemRaw] = Field(default_factory=list)


def _format_home_tree_for_prompt(home_tree: dict[str, Any]) -> str:
    lines: list[str] = []
    for fl in home_tree.get("floors", []):
        for r in fl.get("rooms", []):
            lines.append(f"- Room(id={r['id']}, name={r['name']})")
            for f in r.get("furniture", []):
                comps = ", ".join(f"{c['name']}(id={c['id']})" for c in f.get("compartments", []))
                lines.append(f"  - Furniture(id={f['id']}, name={f['name']}, type={f['furniture_type']}): [{comps}]")
    return "\n".join(lines) if lines else "(未登録)"


def analyze_storage_photo(
    vlm_client: VLMClient,
    vlm_image_path: Path,
    ref_width: int,
    ref_height: int,
    home_tree: dict[str, Any],
    hint_room_id: str | None = None,
    hint_furniture_id: str | None = None,
    hint_compartment_id: str | None = None,
    existing_compartment_items: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    tree_text = _format_home_tree_for_prompt(home_tree)
    prompt = f"""あなたは家庭内在庫管理AIです。棚・冷蔵庫・引き出し・机などの写真を解析し、写っているアイテムと保管場所をJSON *のみ* で出力してください。

登録済みの家の空間ツリー:
{tree_text}

ルール:
1. 写真に写っている主な日用品・食品・文房具・ガジェット・収納箱をすべて検出してください（背景の壁や棚板そのものは除く）。
2. 各アイテムの bbox は必ず名前付きキー {{"xmin": 0-1000, "ymin": 0-1000, "xmax": 0-1000, "ymax": 0-1000}} で出力してください（左上=0, 右下=1000）。
3. パッケージに「賞味期限」または「消費期限」の日付が印字されて読める場合のみ printed_expiry_raw にそのまま記載し、expiry_kind を "best_before"（賞味期限）/ "use_by"（消費期限）/ "unknown" で指定してください。読めない場合は null。
4. visual_desc には後から見た目で検索できる特徴を日本語で簡潔に記載（例: "赤いキャップのボトル", "白いプラスチック収納箱"）。
5. 検出対象が無い空の棚の場合は detected_items を [] にしてください。

出力JSONスキーマ:
{{
  "matched_room_id": "{hint_room_id or ''}" または該当IDまたはnull,
  "matched_furniture_id": "{hint_furniture_id or ''}" または該当IDまたはnull,
  "matched_compartment_id": "{hint_compartment_id or ''}" または該当IDまたはnull,
  "suggested_location_label": "冷蔵庫のドアポケット",
  "detected_items": [
    {{
      "name": "醤油",
      "category": "food",
      "aliases": ["しょうゆ", "濃口醤油"],
      "visual_desc": "赤いキャップの透明ボトル",
      "bbox": {{"xmin": 120, "ymin": 300, "xmax": 260, "ymax": 720}},
      "is_food": true,
      "printed_expiry_raw": "2027.05.10",
      "expiry_kind": "best_before",
      "quantity_hint": 1
    }}
  ]
}}
"""

    parsed, model_id = vlm_client.generate_structured(
        prompt=prompt,
        image_path=vlm_image_path,
        schema=StoragePhotoAnalysisRaw,
        max_tokens=2048,
    )

    today = dt.datetime.now(JST).date()
    # Group duplicate detections of the same (name, expiry_date) on the same shelf into 1 item with quantity + multiple bboxes (F-09)
    grouped: dict[tuple[str, str | None], dict[str, Any]] = {}
    for raw_item in parsed.detected_items:
        clean_name = raw_item.name.strip()
        if not clean_name:
            continue
        nb = normalize_bbox(raw_item.bbox, ref_width=ref_width, ref_height=ref_height)
        date_res = normalize_ocr_date(raw_item.printed_expiry_raw, captured_date=today)
        kind = raw_item.expiry_kind if raw_item.expiry_kind in (EXPIRY_BEST_BEFORE, EXPIRY_USE_BY) else EXPIRY_UNKNOWN
        key = (clean_name, date_res.iso_date)

        if key in grouped:
            entry = grouped[key]
            entry["quantity"] += max(1, int(raw_item.quantity_hint or 1))
            if nb:
                entry["bboxes"].append(nb)
        else:
            grouped[key] = {
                "name": clean_name,
                "category": raw_item.category or ("food" if raw_item.is_food else "other"),
                "aliases": [a.strip() for a in raw_item.aliases if a.strip()],
                "visual_desc": raw_item.visual_desc.strip(),
                "bboxes": [nb] if nb else [],
                "pin_x": round((nb["xmin"] + nb["xmax"]) / 2.0, 4) if nb else 0.5,
                "pin_y": round((nb["ymin"] + nb["ymax"]) / 2.0, 4) if nb else 0.5,
                "is_food": bool(raw_item.is_food),
                "expiry_date": date_res.iso_date,
                "expiry_kind": kind if date_res.iso_date else EXPIRY_BEST_BEFORE,
                "expiry_needs_confirmation": date_res.needs_confirmation or (bool(date_res.iso_date) and kind == EXPIRY_UNKNOWN),
                "quantity": max(1, int(raw_item.quantity_hint or 1)),
            }

    detected_list = list(grouped.values())
    detected_names = {d["name"] for d in detected_list}

    # Compartment diff check: suggest missing items previously stored in this same compartment
    missing_candidates: list[dict[str, Any]] = []
    for prev in existing_compartment_items or []:
        if prev["name"] not in detected_names:
            missing_candidates.append(
                {
                    "id": prev["id"],
                    "name": prev["name"],
                    "previous_quantity": int(prev.get("quantity") or 1),
                }
            )

    return {
        "model_used": model_id,
        "matched_room_id": hint_room_id or parsed.matched_room_id or None,
        "matched_furniture_id": hint_furniture_id or parsed.matched_furniture_id or None,
        "matched_compartment_id": hint_compartment_id or parsed.matched_compartment_id or None,
        "suggested_location_label": parsed.suggested_location_label,
        "detected_items": detected_list,
        "missing_from_previous": missing_candidates,
    }


# ---------------------------------------------------------------------------
# 3. Query-by-Photo Task
# ---------------------------------------------------------------------------


class QueryPhotoRaw(BaseModel):
    item_name: str = ""
    keywords: list[str] = Field(default_factory=list)
    visual_desc: str = ""


def analyze_query_photo(vlm_client: VLMClient, vlm_image_path: Path) -> dict[str, Any]:
    prompt = (
        "写真の中央に写っている物を特定し、家庭内在庫を検索するための日本語キーワードをJSONのみで出力してください。\n"
        'スキーマ: {"item_name": "単三電池", "keywords": ["電池", "乾電池", "アルカリ"], "visual_desc": "金と黒の乾電池"}'
    )
    parsed, model_id = vlm_client.generate_structured(
        prompt=prompt,
        image_path=vlm_image_path,
        schema=QueryPhotoRaw,
        max_tokens=300,
    )
    return {
        "model_used": model_id,
        "item_name": parsed.item_name.strip(),
        "keywords": [k.strip() for k in parsed.keywords if k.strip()],
        "visual_desc": parsed.visual_desc.strip(),
    }
