"""Async photo analysis jobs, HITL commit, and manual photo annotations (/api/v1/photos/*, /api/v1/jobs/*)."""

from __future__ import annotations

import datetime as dt
import json
import logging
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, File, Form, Header, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from shelf_aware.ai.embedding_client import EmbeddingClient
from shelf_aware.ai.vlm_tasks import analyze_storage_photo
from shelf_aware.constants import (
    EXPIRY_BEST_BEFORE,
    JST,
    STATUS_MANUAL_OR_OCR,
    STATUS_UNPROCESSED,
)
from shelf_aware.media.processor import MediaValidationError, generate_item_crop, process_and_save_media
from shelf_aware.rag_core import current_trace_id, run_estimation_task

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["photos"])


def _service(request: Request):
    return request.app.state.rag_service


class CommitItemInput(BaseModel):
    name: str
    category: str = "other"
    aliases: list[str] = Field(default_factory=list)
    visual_desc: str = ""
    notes: str = ""
    quantity: int = 1
    quantity_unit: str = ""
    bboxes: list[dict[str, float]] = Field(default_factory=list)
    pin_x: float | None = None
    pin_y: float | None = None
    expiry_date: str | None = None
    expiry_kind: str = EXPIRY_BEST_BEFORE


class AnnotationInput(BaseModel):
    label_text: str
    geometry: dict[str, Any] = Field(default_factory=dict)
    annotation_type: str = "zone_box"
    color_hex: str = "#f59e0b"


class PhotoCommitRequest(BaseModel):
    room_id: str | None = None
    furniture_id: str | None = None
    compartment_id: str | None = None
    legacy_location: str = ""
    items: list[CommitItemInput] = Field(default_factory=list)
    annotations: list[AnnotationInput] = Field(default_factory=list)
    consumed_item_ids: list[str] = Field(default_factory=list)


def _run_storage_photo_job(
    service,
    job_id: str,
    snapshot_id: str,
    vlm_path: Path,
    vlm_w: int,
    vlm_h: int,
    hint_room_id: str | None,
    hint_furniture_id: str | None,
    hint_compartment_id: str | None,
):
    service.dao.spatial.update_job(job_id, "running")
    try:
        tree = service.dao.spatial.get_full_home_tree()
        existing_items: list[dict[str, Any]] = []
        if hint_compartment_id:
            existing_items = [
                dict(r)
                for r in service.dao.conn.execute(
                    "SELECT id, name, quantity FROM items WHERE compartment_id = ?",
                    (hint_compartment_id,),
                ).fetchall()
            ]
        result = analyze_storage_photo(
            service.vlm_client,
            vlm_image_path=vlm_path,
            ref_width=vlm_w,
            ref_height=vlm_h,
            home_tree=tree,
            hint_room_id=hint_room_id,
            hint_furniture_id=hint_furniture_id,
            hint_compartment_id=hint_compartment_id,
            existing_compartment_items=existing_items,
        )
        result["snapshot_id"] = snapshot_id
        service.dao.spatial.update_job(job_id, "succeeded", result=result)
    except Exception as e:
        logger.error(f"Storage photo VLM job {job_id} failed: {e}", exc_info=True)
        service.dao.spatial.update_job(job_id, "failed", error_detail=str(e)[:300])


@router.post("/photos/jobs", status_code=202)
async def create_photo_analysis_job(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    room_id: str | None = Form(None),
    furniture_id: str | None = Form(None),
    compartment_id: str | None = Form(None),
    local_only: bool = Form(False),
):
    """Upload a storage/room photo (JPEG/PNG/WebP/raw HEIC), strip EXIF/GPS, and launch async VLM job or local-only draft."""
    service = _service(request)
    raw = await file.read()
    snap_id = f"snap-{uuid.uuid4().hex[:10]}"
    try:
        media = process_and_save_media(raw, media_id=snap_id, kind="snapshot", filename=file.filename or "")
    except MediaValidationError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))

    # Deduplicate identical image retries within 10 minutes (F-18)
    if not local_only:
        existing = service.dao.spatial.find_recent_job("storage_photo", media.sha256, within_minutes=10)
        if existing:
            snap = service.dao.spatial.get_snapshot(existing["snapshot_id"]) if existing.get("snapshot_id") else None
            return {
                "job_id": existing["id"],
                "snapshot_id": existing.get("snapshot_id"),
                "status": existing["status"],
                "image_url": f"/media/snapshots/{Path(snap['image_path']).name}" if snap else None,
                "deduplicated": True,
            }

    service.dao.spatial.create_snapshot(
        snapshot_id=snap_id,
        image_path=str(media.display_path),
        vlm_image_path=str(media.vlm_path),
        thumb_path=str(media.thumb_path),
        orig_width_px=media.width_px,
        orig_height_px=media.height_px,
        room_id=room_id or None,
        furniture_id=furniture_id or None,
        compartment_id=compartment_id or None,
        is_cloud_analyzed=not local_only,
    )
    image_url = f"/media/snapshots/{media.display_path.name}"

    job = service.dao.spatial.create_job("storage_photo", media.sha256, snapshot_id=snap_id)
    if local_only:
        # Privacy mode: zero cloud transmission, immediately ready for manual pinning
        service.dao.spatial.update_job(
            job["id"],
            "succeeded",
            result={
                "model_used": "local_only",
                "snapshot_id": snap_id,
                "matched_room_id": room_id or None,
                "matched_furniture_id": furniture_id or None,
                "matched_compartment_id": compartment_id or None,
                "suggested_location_label": "",
                "detected_items": [],
                "missing_from_previous": [],
            },
        )
        return {"job_id": job["id"], "snapshot_id": snap_id, "status": "succeeded", "image_url": image_url}

    background_tasks.add_task(
        _run_storage_photo_job,
        service,
        job["id"],
        snap_id,
        media.vlm_path,
        media.vlm_width_px,
        media.vlm_height_px,
        room_id or None,
        furniture_id or None,
        compartment_id or None,
    )
    return {"job_id": job["id"], "snapshot_id": snap_id, "status": "queued", "image_url": image_url}


@router.get("/jobs/{job_id}")
def get_analysis_job(job_id: str, request: Request):
    job = _service(request).dao.spatial.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    snap = _service(request).dao.spatial.get_snapshot(job["snapshot_id"]) if job.get("snapshot_id") else None
    if snap:
        job["image_url"] = f"/media/snapshots/{Path(snap['image_path']).name}"
        job["thumb_url"] = f"/media/snapshots/{Path(snap['thumb_path']).name}"
    return job


@router.post("/photos/{snapshot_id}/commit")
def commit_photo_items(
    snapshot_id: str,
    body: PhotoCommitRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    """Commit human-verified items, manual annotations, and optional consumed-item removals for a snapshot."""
    service = _service(request)
    if idempotency_key:
        cached = service.dao.conn.execute(
            "SELECT response_json FROM commit_idempotency WHERE key = ?",
            (idempotency_key,),
        ).fetchone()
        if cached:
            return json.loads(cached["response_json"])

    snap = service.dao.spatial.get_snapshot(snapshot_id)
    if not snap:
        raise HTTPException(status_code=404, detail="Snapshot not found")

    service.dao.spatial.update_snapshot_location(snapshot_id, body.room_id, body.furniture_id, body.compartment_id)
    loc_label = service.dao.spatial.build_location_path(
        body.room_id, body.furniture_id, body.compartment_id, body.legacy_location
    )

    saved_items: list[dict[str, Any]] = []
    source_path = Path(snap["image_path"])

    for entry in body.items:
        clean_name = entry.name.strip()
        if not clean_name:
            continue

        crop_path_str: str | None = None
        if entry.bboxes and source_path.exists():
            crop_id = f"crop-{uuid.uuid4().hex[:10]}"
            crop_p = generate_item_crop(source_path, entry.bboxes[0], crop_id=crop_id)
            if crop_p:
                crop_path_str = str(crop_p)

        is_est = STATUS_MANUAL_OR_OCR if entry.expiry_date else STATUS_UNPROCESSED
        item = service.dao.add_or_update_item(
            clean_name,
            loc_label,
            room_id=body.room_id,
            furniture_id=body.furniture_id,
            compartment_id=body.compartment_id,
            category=entry.category,
            aliases=entry.aliases,
            visual_desc=entry.visual_desc,
            notes=entry.notes,
            quantity=entry.quantity,
            quantity_unit=entry.quantity_unit,
            snapshot_id=snapshot_id,
            bboxes=entry.bboxes,
            pin_x=entry.pin_x,
            pin_y=entry.pin_y,
            crop_thumb_path=crop_path_str,
            expiry_date=entry.expiry_date,
            expiry_kind=entry.expiry_kind,
            is_estimated=is_est,
            reset_expiry_on_conflict=not bool(entry.expiry_date),
        )
        saved_items.append({"id": item["id"], "name": item["name"], "quantity": item["quantity"]})

        if service.list_client.is_active():
            background_tasks.add_task(service.list_client.remove_item, clean_name)

        if is_est == STATUS_UNPROCESSED:
            background_tasks.add_task(
                run_estimation_task,
                item["id"],
                item["name"],
                service.estimator,
                service.dao,
                current_trace_id(),
            )

    saved_annotations: list[dict[str, Any]] = []
    for ann in body.annotations:
        if not ann.label_text.strip():
            continue
        emb_blob, emb_ver = None, None
        if service.dao.embedding_client is not None:
            try:
                vec = service.dao.embedding_client.embed_passages([ann.label_text.strip()])[0]
                emb_blob = EmbeddingClient.to_blob(vec)
                emb_ver = service.dao.embedding_client.version
            except Exception:
                pass
        saved_annotations.append(
            service.dao.spatial.add_annotation(
                snapshot_id=snapshot_id,
                label_text=ann.label_text.strip(),
                geometry=ann.geometry,
                annotation_type=ann.annotation_type,
                color_hex=ann.color_hex,
                embedding=emb_blob,
                embedding_version=emb_ver,
            )
        )

    consumed_names: list[str] = []
    for cid in body.consumed_item_ids:
        deleted = service.dao.delete_item(cid)
        if deleted:
            consumed_names.append(deleted["name"])
            if service.list_client.is_active():
                background_tasks.add_task(service.list_client.add_item, deleted["name"])

    response_payload = {
        "snapshot_id": snapshot_id,
        "saved_items": saved_items,
        "saved_annotations": saved_annotations,
        "consumed_items": consumed_names,
    }
    if idempotency_key:
        with service.dao.conn:
            service.dao.conn.execute(
                "INSERT OR REPLACE INTO commit_idempotency (key, response_json, created_at) VALUES (?, ?, ?)",
                (idempotency_key, json.dumps(response_payload, ensure_ascii=False), dt.datetime.now(JST).isoformat()),
            )
    return response_payload


@router.get("/photos/{snapshot_id}")
def get_photo_detail(snapshot_id: str, request: Request):
    service = _service(request)
    snap = service.dao.spatial.get_snapshot(snapshot_id)
    if not snap:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    items = service.dao.search_repo.search("", limit=200)
    snap_items = [it for it in items if it.get("snapshot_id") == snapshot_id]
    annotations = service.dao.spatial.list_annotations(snapshot_id)
    return {
        "snapshot": {
            **snap,
            "image_url": f"/media/snapshots/{Path(snap['image_path']).name}",
            "thumb_url": f"/media/snapshots/{Path(snap['thumb_path']).name}",
        },
        "items": snap_items,
        "annotations": annotations,
    }


@router.post("/photos/{snapshot_id}/annotations")
def add_photo_annotation(snapshot_id: str, body: AnnotationInput, request: Request):
    service = _service(request)
    if not service.dao.spatial.get_snapshot(snapshot_id):
        raise HTTPException(status_code=404, detail="Snapshot not found")
    emb_blob, emb_ver = None, None
    if service.dao.embedding_client is not None:
        try:
            vec = service.dao.embedding_client.embed_passages([body.label_text.strip()])[0]
            emb_blob = EmbeddingClient.to_blob(vec)
            emb_ver = service.dao.embedding_client.version
        except Exception:
            pass
    return service.dao.spatial.add_annotation(
        snapshot_id=snapshot_id,
        label_text=body.label_text.strip(),
        geometry=body.geometry,
        annotation_type=body.annotation_type,
        color_hex=body.color_hex,
        embedding=emb_blob,
        embedding_version=emb_ver,
    )


@router.delete("/photos/annotations/{annotation_id}")
def delete_photo_annotation(annotation_id: str, request: Request):
    deleted = _service(request).dao.spatial.delete_annotation(annotation_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Annotation not found")
    return {"deleted": True}
