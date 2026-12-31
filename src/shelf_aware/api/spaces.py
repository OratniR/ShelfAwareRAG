"""Spatial hierarchy & floorplan import endpoints (/api/v1/spaces/*)."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from shelf_aware.ai.vlm_tasks import parse_floorplan_image
from shelf_aware.media.processor import MediaValidationError, process_and_save_media

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/spaces", tags=["spaces"])


def _service(request: Request):
    return request.app.state.rag_service


class FloorCreate(BaseModel):
    name: str
    level_order: int = 1
    width_m: float = 10.0
    depth_m: float = 8.0


class FloorLayoutSave(BaseModel):
    expected_version: int | None = None
    width_m: float | None = None
    depth_m: float | None = None
    px_per_meter: float | None = None
    rooms: list[dict[str, Any]] = Field(default_factory=list)


class RoomCreate(BaseModel):
    floor_id: str
    name: str
    room_type: str = "other"
    polygon: list[list[float]] | None = None
    aliases: list[str] = Field(default_factory=list)
    wall_height_m: float = 2.4
    color_hex: str = "#e2e8f0"


class FurnitureCreate(BaseModel):
    room_id: str
    name: str
    furniture_type: str = "shelf"
    x_m: float = 1.0
    y_m: float = 1.0
    width_m: float = 0.8
    depth_m: float = 0.4
    height_m: float = 1.2
    elevation_m: float = 0.0
    rotation_deg: float = 0.0
    color_hex: str = "#94a3b8"
    aliases: list[str] = Field(default_factory=list)
    shelf_count: int | None = None


class CompartmentCreate(BaseModel):
    furniture_id: str
    name: str
    level_index: int = 0
    relative_z_ratio: float = 0.5


class FloorPatch(BaseModel):
    name: str | None = None
    width_m: float | None = None
    depth_m: float | None = None
    px_per_meter: float | None = None


class RoomPatch(BaseModel):
    name: str | None = None
    room_type: str | None = None
    polygon: list[list[float]] | None = None
    aliases: list[str] | None = None
    wall_height_m: float | None = None
    color_hex: str | None = None


class FurniturePatch(BaseModel):
    room_id: str | None = None
    name: str | None = None
    furniture_type: str | None = None
    x_m: float | None = None
    y_m: float | None = None
    width_m: float | None = None
    depth_m: float | None = None
    height_m: float | None = None
    elevation_m: float | None = None
    rotation_deg: float | None = None
    color_hex: str | None = None
    aliases: list[str] | None = None


class CompartmentPatch(BaseModel):
    name: str | None = None
    level_index: int | None = None
    relative_z_ratio: float | None = None


@router.get("/tree")
def get_home_tree(request: Request):
    return _service(request).dao.spatial.get_full_home_tree()


@router.post("/floors")
def create_floor(body: FloorCreate, request: Request):
    return _service(request).dao.spatial.create_floor(
        name=body.name,
        level_order=body.level_order,
        width_m=body.width_m,
        depth_m=body.depth_m,
    )


@router.put("/floors/{floor_id}/layout")
def save_floor_layout(floor_id: str, body: FloorLayoutSave, request: Request):
    ok, res = _service(request).dao.spatial.save_floor_layout(
        floor_id=floor_id,
        rooms_payload=body.rooms,
        expected_version=body.expected_version,
        width_m=body.width_m,
        depth_m=body.depth_m,
        px_per_meter=body.px_per_meter,
    )
    if not ok:
        if res.get("error") == "version_conflict":
            raise HTTPException(status_code=409, detail=res)
        raise HTTPException(status_code=404, detail=res)
    return res


def _run_floorplan_job(service, job_id: str, floor_id: str, vlm_path, vlm_w: int, vlm_h: int, hint: str):
    service.dao.spatial.update_job(job_id, "running")
    try:
        extracted = parse_floorplan_image(
            service.vlm_client,
            vlm_image_path=vlm_path,
            ref_width=vlm_w,
            ref_height=vlm_h,
            hint=hint,
        )
        service.dao.spatial.update_job(job_id, "succeeded", result=extracted)
    except Exception as e:
        logger.error(f"Floorplan VLM job {job_id} failed: {e}", exc_info=True)
        service.dao.spatial.update_job(job_id, "failed", error_detail=str(e)[:300])


@router.post("/floors/{floor_id}/floorplan-jobs", status_code=202)
async def upload_floorplan_job(
    floor_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    hint: str = Form(""),
    local_only: bool = Form(False),
    page_index: int = Form(0),
):
    """Upload a floor plan image/PDF, strip EXIF, attach as 2D trace layer, and optionally run async VLM extraction."""
    service = _service(request)
    raw = await file.read()
    media_id = f"fp-{uuid.uuid4().hex[:10]}"
    try:
        media = process_and_save_media(raw, media_id=media_id, kind="floorplan", filename=file.filename or "", page_index=page_index)
    except MediaValidationError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))

    rel_url = f"/media/floorplans/{media.display_path.name}"
    service.dao.spatial.update_floor_metadata(floor_id, floorplan_image_path=rel_url)

    if local_only:
        job = service.dao.spatial.create_job("floorplan", media.sha256, floor_id=floor_id)
        service.dao.spatial.update_job(
            job["id"],
            "succeeded",
            result={"model_used": "local_only", "floorplan_url": rel_url, "rooms": []},
        )
        return {"job_id": job["id"], "status": "succeeded", "floorplan_url": rel_url}

    existing = service.dao.spatial.find_recent_job("floorplan", media.sha256, within_minutes=10)
    if existing:
        return {"job_id": existing["id"], "status": existing["status"], "floorplan_url": rel_url, "deduplicated": True}

    job = service.dao.spatial.create_job("floorplan", media.sha256, floor_id=floor_id)
    background_tasks.add_task(
        _run_floorplan_job,
        service,
        job["id"],
        floor_id,
        media.vlm_path,
        media.vlm_width_px,
        media.vlm_height_px,
        hint,
    )
    return {"job_id": job["id"], "status": "queued", "floorplan_url": rel_url}


@router.post("/rooms")
def create_room(body: RoomCreate, request: Request):
    return _service(request).dao.spatial.create_room(
        floor_id=body.floor_id,
        name=body.name,
        room_type=body.room_type,
        polygon=body.polygon,
        aliases=body.aliases,
        wall_height_m=body.wall_height_m,
        color_hex=body.color_hex,
    )


@router.post("/furniture")
def create_furniture(body: FurnitureCreate, request: Request):
    return _service(request).dao.spatial.create_furniture(
        room_id=body.room_id,
        name=body.name,
        furniture_type=body.furniture_type,
        x_m=body.x_m,
        y_m=body.y_m,
        width_m=body.width_m,
        depth_m=body.depth_m,
        height_m=body.height_m,
        elevation_m=body.elevation_m,
        rotation_deg=body.rotation_deg,
        color_hex=body.color_hex,
        aliases=body.aliases,
        shelf_count=body.shelf_count,
    )


@router.post("/compartments")
def create_compartment(body: CompartmentCreate, request: Request):
    return _service(request).dao.spatial.create_compartment(
        furniture_id=body.furniture_id,
        name=body.name,
        level_index=body.level_index,
        relative_z_ratio=body.relative_z_ratio,
    )


@router.patch("/floors/{floor_id}")
def patch_floor(floor_id: str, body: FloorPatch, request: Request):
    res = _service(request).dao.spatial.update_floor_metadata(
        floor_id,
        name=body.name,
        width_m=body.width_m,
        depth_m=body.depth_m,
        px_per_meter=body.px_per_meter,
    )
    if not res:
        raise HTTPException(status_code=404, detail="Floor not found")
    return res


@router.delete("/floors/{floor_id}")
def delete_floor(floor_id: str, request: Request):
    ok, reason = _service(request).dao.spatial.delete_floor(floor_id)
    if not ok:
        raise HTTPException(status_code=400 if reason == "cannot_delete_last_floor" else 404, detail=reason)
    return {"deleted": True}


@router.patch("/rooms/{room_id}")
def patch_room(room_id: str, body: RoomPatch, request: Request):
    res = _service(request).dao.spatial.update_room(room_id, body.model_dump(exclude_unset=True))
    if not res:
        raise HTTPException(status_code=404, detail="Room not found")
    return res


@router.delete("/rooms/{room_id}")
def delete_room(room_id: str, request: Request):
    if not _service(request).dao.spatial.delete_room(room_id):
        raise HTTPException(status_code=404, detail="Room not found")
    return {"deleted": True}


@router.patch("/furniture/{furniture_id}")
def patch_furniture(furniture_id: str, body: FurniturePatch, request: Request):
    res = _service(request).dao.spatial.update_furniture(furniture_id, body.model_dump(exclude_unset=True))
    if not res:
        raise HTTPException(status_code=404, detail="Furniture not found")
    return res


@router.delete("/furniture/{furniture_id}")
def delete_furniture(furniture_id: str, request: Request):
    if not _service(request).dao.spatial.delete_furniture(furniture_id):
        raise HTTPException(status_code=404, detail="Furniture not found")
    return {"deleted": True}


@router.patch("/compartments/{compartment_id}")
def patch_compartment(compartment_id: str, body: CompartmentPatch, request: Request):
    res = _service(request).dao.spatial.update_compartment(compartment_id, body.model_dump(exclude_unset=True))
    if not res:
        raise HTTPException(status_code=404, detail="Compartment not found")
    return res


@router.delete("/compartments/{compartment_id}")
def delete_compartment(compartment_id: str, request: Request):
    if not _service(request).dao.spatial.delete_compartment(compartment_id):
        raise HTTPException(status_code=404, detail="Compartment not found")
    return {"deleted": True}
