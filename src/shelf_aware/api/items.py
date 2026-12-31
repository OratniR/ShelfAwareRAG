"""Inventory CRUD, lightweight summary, hybrid visual search, ping, and settings endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field

from shelf_aware.ai.vlm_tasks import analyze_query_photo
from shelf_aware.constants import EXPIRY_BEST_BEFORE, STATUS_MANUAL_OR_OCR, STATUS_UNPROCESSED
from shelf_aware.media.processor import MediaValidationError, process_and_save_media
from shelf_aware.rag_core import current_trace_id, run_estimation_task

router = APIRouter(prefix="/api/v1", tags=["items"])


def _service(request: Request):
    return request.app.state.rag_service


class ItemCreateRequest(BaseModel):
    name: str
    category: str = "other"
    aliases: list[str] = Field(default_factory=list)
    visual_desc: str = ""
    notes: str = ""
    quantity: int = 1
    quantity_unit: str = ""
    room_id: str | None = None
    furniture_id: str | None = None
    compartment_id: str | None = None
    legacy_location: str = ""
    expiry_date: str | None = None
    expiry_kind: str = EXPIRY_BEST_BEFORE


class ItemPatchRequest(BaseModel):
    expected_version: int | None = None
    name: str | None = None
    category: str | None = None
    aliases: list[str] | None = None
    visual_desc: str | None = None
    notes: str | None = None
    quantity: int | None = None
    quantity_unit: str | None = None
    room_id: str | None = None
    furniture_id: str | None = None
    compartment_id: str | None = None
    legacy_location: str | None = None
    expiry_date: str | None = None
    expiry_kind: str | None = None
    is_estimated: int | None = None
    pin_x: float | None = None
    pin_y: float | None = None
    bboxes: list[dict[str, float]] | None = None


class QuantityAdjustRequest(BaseModel):
    delta: int


@router.get("/ping")
def ping():
    """Minimal endpoint for client-side LAN Direct vs Cellular RTT detection (iOS Safari compatible)."""
    return {"ok": True}


@router.get("/items")
def list_items(
    request: Request,
    q: str = Query(""),
    category: str | None = Query(None),
    room_id: str | None = Query(None),
    furniture_id: str | None = Query(None),
    expiring_within_days: int | None = Query(None),
    unplaced_only: bool = Query(False),
    limit: int = Query(100, ge=1, le=500),
):
    results = _service(request).dao.search_repo.search(
        q,
        category=category,
        room_id=room_id,
        furniture_id=furniture_id,
        expiring_within_days=expiring_within_days,
        unplaced_only=unplaced_only,
        limit=limit,
    )
    return {"items": results, "total": len(results)}


@router.get("/items/summary")
def list_items_summary(request: Request, limit: int = Query(200, ge=1, le=500)):
    """Ultra-lightweight inventory payload (< 30KB) optimized for out-of-home mobile access."""
    items = _service(request).dao.search_repo.search("", limit=limit)
    compact = [
        {
            "id": it["id"],
            "name": it["name"],
            "category": it["category"],
            "quantity": it["quantity"],
            "quantity_unit": it["quantity_unit"],
            "location_path": it["location_path"],
            "room_id": it["room_id"],
            "furniture_id": it["furniture_id"],
            "compartment_id": it["compartment_id"],
            "crop_thumb_url": it["crop_thumb_url"],
            "expiry_date": it["expiry_date"],
            "expiry_kind": it["expiry_kind"],
            "days_left": it["days_left"],
            "is_urgent": it["is_urgent"],
            "is_estimated": it["is_estimated"],
            "version": it["version"],
        }
        for it in items
        if it["result_type"] == "item"
    ]
    urgent = sorted(
        [c for c in compact if c["is_urgent"]],
        key=lambda x: (x["days_left"] if x["days_left"] is not None else 999),
    )
    return {"urgent": urgent, "items": compact, "total": len(compact)}


@router.post("/items")
def create_item(body: ItemCreateRequest, request: Request, background_tasks: BackgroundTasks):
    service = _service(request)
    loc_label = service.dao.spatial.build_location_path(
        body.room_id, body.furniture_id, body.compartment_id, body.legacy_location
    )
    is_est = STATUS_MANUAL_OR_OCR if body.expiry_date else STATUS_UNPROCESSED
    item = service.dao.add_or_update_item(
        body.name,
        loc_label,
        room_id=body.room_id,
        furniture_id=body.furniture_id,
        compartment_id=body.compartment_id,
        category=body.category,
        aliases=body.aliases,
        visual_desc=body.visual_desc,
        notes=body.notes,
        quantity=body.quantity,
        quantity_unit=body.quantity_unit,
        expiry_date=body.expiry_date,
        expiry_kind=body.expiry_kind,
        is_estimated=is_est,
        reset_expiry_on_conflict=not bool(body.expiry_date),
    )
    if service.list_client.is_active():
        background_tasks.add_task(service.list_client.remove_item, item["name"])
    if is_est == STATUS_UNPROCESSED:
        background_tasks.add_task(
            run_estimation_task,
            item["id"],
            item["name"],
            service.estimator,
            service.dao,
            current_trace_id(),
        )
    return item


@router.patch("/items/{item_id}")
def patch_item(item_id: str, body: ItemPatchRequest, request: Request):
    updates = body.model_dump(exclude_unset=True, exclude={"expected_version"})
    status, row = _service(request).dao.patch_item(item_id, updates, expected_version=body.expected_version)
    if status == "not_found":
        raise HTTPException(status_code=404, detail="Item not found")
    if status == "conflict":
        raise HTTPException(status_code=409, detail={"error": "version_conflict", "current_version": row["version"]})
    row.pop("embedding", None)
    return row


@router.post("/items/{item_id}/quantity")
def adjust_item_quantity(
    item_id: str,
    body: QuantityAdjustRequest,
    request: Request,
    background_tasks: BackgroundTasks,
):
    service = _service(request)
    status, row = service.dao.adjust_quantity(item_id, body.delta)
    if status == "not_found":
        raise HTTPException(status_code=404, detail="Item not found")
    if status == "deleted" and row and service.list_client.is_active():
        background_tasks.add_task(service.list_client.add_item, row["name"])
    if row:
        row.pop("embedding", None)
    return {"status": status, "item": row}


@router.delete("/items/{item_id}")
def delete_item(item_id: str, request: Request, background_tasks: BackgroundTasks):
    service = _service(request)
    deleted = service.dao.delete_item(item_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Item not found")
    if service.list_client.is_active():
        background_tasks.add_task(service.list_client.add_item, deleted["name"])
    return {"deleted": True, "name": deleted["name"]}


@router.get("/search")
def search_items(
    request: Request,
    q: str = Query(""),
    category: str | None = Query(None),
    room_id: str | None = Query(None),
    furniture_id: str | None = Query(None),
    expiring_within_days: int | None = Query(None),
    unplaced_only: bool = Query(False),
    limit: int = Query(30, ge=1, le=200),
):
    results = _service(request).dao.search_repo.search(
        q,
        category=category,
        room_id=room_id,
        furniture_id=furniture_id,
        expiring_within_days=expiring_within_days,
        unplaced_only=unplaced_only,
        limit=limit,
    )
    return {"query": q, "results": results, "total": len(results)}


@router.post("/search/by-image")
async def search_by_image(request: Request, file: UploadFile = File(...)):
    """Identify an object in a photo via Free VLM, then search the Digital Twin locally."""
    service = _service(request)
    raw = await file.read()
    tmp_id = f"qimg-{uuid.uuid4().hex[:8]}"
    try:
        media = process_and_save_media(raw, media_id=tmp_id, kind="snapshot", filename=file.filename or "")
    except MediaValidationError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))

    try:
        extracted = analyze_query_photo(service.vlm_client, media.vlm_path)
    finally:
        for p in (media.display_path, media.vlm_path, media.thumb_path):
            p.unlink(missing_ok=True)

    query_text = " ".join([extracted.get("item_name", ""), *extracted.get("keywords", [])]).strip()
    results = service.dao.search_repo.search(query_text, limit=15) if query_text else []
    return {"extracted": extracted, "results": results}


@router.get("/settings/vlm-status")
def get_vlm_status(request: Request):
    service = _service(request)
    return {
        "vlm": service.vlm_client.get_status(),
        "brave_monthly_used": service.dao.get_current_usage("brave_search", period_type="month"),
        "brave_monthly_limit": 2000,
        "notion_active": service.list_client.is_active(),
    }
