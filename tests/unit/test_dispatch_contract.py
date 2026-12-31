"""Backward-compatibility contract tests for POST /dispatch (F-24) and spatial resolution."""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from shelf_aware import main
from shelf_aware.rag_core import RAGService


@pytest.fixture
def test_client(tmp_path, monkeypatch):
    monkeypatch.setattr("shelf_aware.database.SQLITE_DB_PATH", tmp_path / "inventory.db")
    monkeypatch.setattr("shelf_aware.database.BACKUP_DIR", tmp_path / "backups")

    svc = RAGService(use_embeddings=False)
    svc.list_client.is_active = MagicMock(return_value=False)

    # Seed a kitchen + fridge + door pocket
    floor_id = svc.dao.spatial.get_full_home_tree()["floors"][0]["id"]
    kitchen = svc.dao.spatial.create_room(floor_id, "キッチン", "kitchen", aliases=["台所"])
    fridge = svc.dao.spatial.create_furniture(kitchen["id"], "冷蔵庫", "fridge")
    svc.dao.spatial.create_furniture(kitchen["id"], "パントリー", "shelf")

    main.app_state["rag_service"] = svc
    main.app.state.rag_service = svc

    client = TestClient(main.app, raise_server_exceptions=False)
    yield client, svc, kitchen, fridge
    svc.dao.conn.close()


def test_dispatch_contract_add_move_query_delete_unknown(test_client, monkeypatch):
    client, svc, kitchen, fridge = test_client
    monkeypatch.setattr("shelf_aware.rag_core.run_estimation_task", MagicMock())

    # 1. Add with spatial resolution
    svc.classify_intent = MagicMock(return_value={"intent": "add", "item_name": "醤油", "location": "冷蔵庫"})
    resp = client.post("/dispatch", json={"text": "醤油を冷蔵庫に入れた"})
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body["answer"], str) and "醤油" in body["answer"] and "冷蔵庫" in body["answer"]
    assert body["intent"] == "add"
    assert "item_id" in body

    saved = svc.dao.get_item("醤油")
    assert saved["room_id"] == kitchen["id"]
    assert saved["furniture_id"] == fridge["id"]
    svc.dao.update_expiry(saved["id"], "2027-08-01")

    # 2. Move preserves expiry date
    svc.classify_intent = MagicMock(return_value={"intent": "move", "item_name": "醤油", "location": "パントリー"})
    resp = client.post("/dispatch", json={"text": "醤油をパントリーに移した"})
    assert resp.status_code == 200
    assert "移動しました" in resp.json()["answer"]
    assert svc.dao.get_item("醤油")["expiry_date"] == "2027-08-01"

    # 3. Query returns location & deep link
    svc.classify_intent = MagicMock(return_value={"intent": "query", "item_name": "醤油"})
    resp = client.post("/dispatch", json={"text": "醤油はどこ？"})
    assert resp.status_code == 200
    qbody = resp.json()
    assert "パントリー" in qbody["answer"]
    assert qbody["deep_link"].startswith("/?focusItem=")

    # 4. Delete
    svc.classify_intent = MagicMock(return_value={"intent": "delete", "item_name": "醤油"})
    resp = client.post("/dispatch", json={"text": "醤油なくなった"})
    assert resp.status_code == 200
    assert "削除" in resp.json()["answer"]
    assert svc.dao.get_item("醤油") is None

    # 5. Unknown & internal error still return HTTP 200 + answer key
    svc.classify_intent = MagicMock(return_value={"intent": "unknown"})
    resp = client.post("/dispatch", json={"text": "あいうえお"})
    assert resp.status_code == 200
    assert isinstance(resp.json()["answer"], str)

    svc.classify_intent = MagicMock(side_effect=RuntimeError("boom"))
    resp = client.post("/dispatch", json={"text": "エラー"})
    assert resp.status_code == 200
    assert "エラー" in resp.json()["answer"]
