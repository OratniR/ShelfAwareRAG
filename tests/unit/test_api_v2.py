"""API tests for v2 spatial layout, async photo jobs, local-only privacy mode, commit idempotency, and search."""

import io
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from shelf_aware import main
from shelf_aware.rag_core import RAGService


def _png_bytes(color=(100, 150, 200)) -> bytes:
    img = Image.new("RGB", (320, 240), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def api_client(tmp_path, monkeypatch):
    monkeypatch.setattr("shelf_aware.database.SQLITE_DB_PATH", tmp_path / "inventory.db")
    monkeypatch.setattr("shelf_aware.database.BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setattr("shelf_aware.media.processor.SNAPSHOTS_DIR", tmp_path / "media" / "snapshots")
    monkeypatch.setattr("shelf_aware.media.processor.FLOORPLANS_DIR", tmp_path / "media" / "floorplans")
    monkeypatch.setattr("shelf_aware.media.processor.CROPS_DIR", tmp_path / "media" / "crops")
    monkeypatch.setattr("shelf_aware.api.photos.run_estimation_task", MagicMock())

    svc = RAGService(use_embeddings=False)
    svc.list_client.is_active = MagicMock(return_value=False)
    main.app_state["rag_service"] = svc
    main.app.state.rag_service = svc

    client = TestClient(main.app)
    yield client, svc
    svc.dao.conn.close()


def test_ping_and_spatial_layout_optimistic_lock(api_client):
    client, _ = api_client
    assert client.get("/api/v1/ping").json() == {"ok": True}

    tree = client.get("/api/v1/spaces/tree").json()
    floor = tree["floors"][0]
    assert floor["version"] == 1

    # Save layout with version=1
    payload = {
        "expected_version": 1,
        "rooms": [
            {
                "name": "リビング",
                "room_type": "living",
                "polygon": [[0, 0], [5, 0], [5, 4], [0, 4]],
                "furniture": [
                    {"name": "テレビ台", "furniture_type": "cabinet", "x_m": 2.5, "y_m": 0.4, "width_m": 1.6, "depth_m": 0.45}
                ],
            }
        ],
    }
    res = client.put(f"/api/v1/spaces/floors/{floor['id']}/layout", json=payload)
    assert res.status_code == 200
    assert res.json()["floors"][0]["version"] == 2
    assert len(res.json()["floors"][0]["rooms"][0]["furniture"][0]["compartments"]) == 2

    # Stale version triggers 409 Conflict
    stale = client.put(f"/api/v1/spaces/floors/{floor['id']}/layout", json=payload)
    assert stale.status_code == 409


def test_local_only_photo_job_commit_idempotency_and_visual_search(api_client):
    client, _ = api_client
    tree = client.get("/api/v1/spaces/tree").json()
    floor_id = tree["floors"][0]["id"]
    room = client.post("/api/v1/spaces/rooms", json={"floor_id": floor_id, "name": "キッチン", "room_type": "kitchen"}).json()
    furn = client.post("/api/v1/spaces/furniture", json={"room_id": room["id"], "name": "冷蔵庫", "furniture_type": "fridge"}).json()
    comp = furn["compartments"][0]

    # Upload with local_only=true (zero cloud VLM call)
    resp = client.post(
        "/api/v1/photos/jobs",
        files={"file": ("fridge.png", _png_bytes(), "image/png")},
        data={"room_id": room["id"], "furniture_id": furn["id"], "compartment_id": comp["id"], "local_only": "true"},
    )
    assert resp.status_code == 202
    job_data = resp.json()
    assert job_data["status"] == "succeeded"
    snap_id = job_data["snapshot_id"]

    # Commit items + handwritten box annotation with Idempotency-Key
    commit_body = {
        "room_id": room["id"],
        "furniture_id": furn["id"],
        "compartment_id": comp["id"],
        "items": [
            {
                "name": "醤油",
                "category": "food",
                "quantity": 2,
                "quantity_unit": "本",
                "bboxes": [{"xmin": 0.1, "ymin": 0.2, "xmax": 0.3, "ymax": 0.7}],
                "expiry_date": "2027-05-01",
                "expiry_kind": "best_before",
            }
        ],
        "annotations": [
            {
                "label_text": "白い保冷ケース",
                "geometry": {"xmin": 0.5, "ymin": 0.5, "xmax": 0.9, "ymax": 0.9},
                "annotation_type": "zone_box",
            }
        ],
    }
    c1 = client.post(f"/api/v1/photos/{snap_id}/commit", json=commit_body, headers={"Idempotency-Key": "key-123"})
    assert c1.status_code == 200
    assert len(c1.json()["saved_items"]) == 1
    assert len(c1.json()["saved_annotations"]) == 1

    # Duplicate commit with same Idempotency-Key returns identical response without duplicating
    c2 = client.post(f"/api/v1/photos/{snap_id}/commit", json=commit_body, headers={"Idempotency-Key": "key-123"})
    assert c2.status_code == 200
    assert c2.json() == c1.json()

    # Search 2-char Japanese query & handwritten box label
    s1 = client.get("/api/v1/search", params={"q": "醤油"}).json()
    assert s1["total"] == 1
    assert s1["results"][0]["location_path"].startswith("キッチン > 冷蔵庫")

    s2 = client.get("/api/v1/search", params={"q": "保冷ケース"}).json()
    assert any(r["result_type"] == "annotation" for r in s2["results"])

    # Lightweight summary endpoint
    summary = client.get("/api/v1/items/summary").json()
    assert summary["total"] == 1
    assert summary["items"][0]["quantity"] == 2
