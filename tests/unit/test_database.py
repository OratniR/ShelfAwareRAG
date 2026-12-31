"""Unit tests for SQLite v2 schema, v1->v2 lossless migration, quantity/optimistic locking, and backups."""

import sqlite3

import pytest

from shelf_aware.constants import (
    STATUS_ESTIMATED,
    STATUS_UNPROCESSED,
)
from shelf_aware.database import InventoryDAO
from shelf_aware.db.backup import create_online_backup


@pytest.fixture
def db_env(tmp_path, monkeypatch):
    db_path = tmp_path / "inventory.db"
    backup_dir = tmp_path / "backups"
    monkeypatch.setattr("shelf_aware.database.SQLITE_DB_PATH", db_path)
    monkeypatch.setattr("shelf_aware.database.BACKUP_DIR", backup_dir)
    return db_path, backup_dir


@pytest.fixture
def dao(db_env):
    instance = InventoryDAO(use_embeddings=False)
    yield instance
    instance.conn.close()


def test_v1_to_v2_lossless_migration_creates_backup_and_preserves_data(db_env):
    db_path, backup_dir = db_env
    conn = sqlite3.connect(str(db_path))
    conn.execute("""
        CREATE TABLE items (
            id TEXT PRIMARY KEY,
            location TEXT NOT NULL,
            updated_at TIMESTAMP NOT NULL,
            expiry_date TIMESTAMP,
            is_estimated INTEGER DEFAULT 0
        )
    """)
    conn.execute("INSERT INTO items VALUES ('醤油', '冷蔵庫', '2026-01-01T00:00:00', '2026-12-31', 1)")
    conn.commit()
    conn.close()

    dao = InventoryDAO(use_embeddings=False)
    try:
        backups = list(backup_dir.glob("inventory_v1_pre_migration_*.db"))
        assert len(backups) == 1

        row = dao.get_item("醤油")
        assert row is not None
        assert row["name"] == "醤油"
        assert row["id"] != "醤油"  # UUID assigned
        assert row["legacy_location"] == "冷蔵庫"
        assert row["expiry_date"] == "2026-12-31"
        assert row["is_estimated"] == 1
        assert row["created_at"] == "2026-01-01T00:00:00"
        assert row["quantity"] == 1

        tree = dao.spatial.get_full_home_tree()
        assert len(tree["floors"]) == 1
        assert tree["floors"][0]["name"] == "1F"
        assert tree["unplaced_item_count"] == 1
    finally:
        dao.conn.close()


def test_add_or_update_resets_estimation_for_fresh_stock(dao):
    dao.add_or_update_item("豆腐", "冷蔵庫")
    dao.update_expiry("豆腐", "2026-09-26")
    assert dao.get_item("豆腐")["is_estimated"] == STATUS_ESTIMATED

    dao.add_or_update_item("豆腐", "冷蔵庫")
    row = dao.get_item("豆腐")
    assert row["expiry_date"] is None
    assert row["is_estimated"] == STATUS_UNPROCESSED
    assert row["attempt_count"] == 0
    assert row["last_error"] is None


def test_move_item_preserves_expiry_and_updates_spatial_location(dao):
    floor_id = dao.spatial.get_full_home_tree()["floors"][0]["id"]
    room = dao.spatial.create_room(floor_id, "キッチン", "kitchen")
    furn = dao.spatial.create_furniture(room["id"], "冷蔵庫", "fridge")
    comp = furn["compartments"][0]

    dao.add_or_update_item("醤油", "テーブル")
    dao.update_expiry("醤油", "2027-06-01")

    moved = dao.move_item(
        "醤油",
        location="キッチン > 冷蔵庫",
        room_id=room["id"],
        furniture_id=furn["id"],
        compartment_id=comp["id"],
    )
    assert moved["expiry_date"] == "2027-06-01"
    assert moved["is_estimated"] == STATUS_ESTIMATED
    assert moved["room_id"] == room["id"]
    assert moved["compartment_id"] == comp["id"]


def test_quantity_adjust_and_delete_on_zero(dao):
    item = dao.add_or_update_item("コーンスープ", "パントリー", quantity=3, quantity_unit="缶")
    status, updated = dao.adjust_quantity(item["id"], -1)
    assert status == "updated"
    assert updated["quantity"] == 2

    status, deleted = dao.adjust_quantity(item["id"], -2)
    assert status == "deleted"
    assert deleted["name"] == "コーンスープ"
    assert dao.get_item(item["id"]) is None


def test_patch_item_optimistic_locking_and_alias_mining(dao):
    item = dao.add_or_update_item("キッコーマン特選丸大豆しょうゆ", "冷蔵庫")
    assert item["version"] == 1

    status, patched = dao.patch_item(item["id"], {"name": "醤油"}, expected_version=1)
    assert status == "ok"
    assert patched["name"] == "醤油"
    assert patched["version"] == 2
    assert "キッコーマン特選丸大豆しょうゆ" in patched["aliases_json"]

    # Stale version triggers conflict
    status, _ = dao.patch_item(item["id"], {"name": "濃口醤油"}, expected_version=1)
    assert status == "conflict"


def test_backfill_and_status_transitions(dao):
    dao.add_or_update_item("未処理", "棚")
    dao.add_or_update_item("失敗", "棚")
    dao.add_or_update_item("推定済", "棚")
    dao.add_or_update_item("対象外", "棚")
    dao.mark_estimation_failed("失敗", "no_days_extracted")
    dao.update_expiry("推定済", "2027-01-01")
    dao.mark_as_non_food("対象外")

    targets = [item["name"] for item in dao.get_items_for_backfill(limit=10, max_attempts=3)]
    assert targets == ["未処理", "失敗"]


def test_usage_counter_month_and_day(dao):
    assert dao.check_and_increment_usage("brave_search", 2, period_type="month") is True
    assert dao.check_and_increment_usage("brave_search", 2, period_type="month") is True
    assert dao.check_and_increment_usage("brave_search", 2, period_type="month") is False
    assert dao.get_current_usage("brave_search", period_type="month") == 2

    assert dao.check_and_increment_usage("vlm_openrouter", 1, period_type="day") is True
    assert dao.check_and_increment_usage("vlm_openrouter", 1, period_type="day") is False


def test_online_backup_is_valid_sqlite(dao, db_env):
    _, backup_dir = db_env
    dao.add_or_update_item("みりん", "キッチン")
    backup_path = create_online_backup(dao.conn, backup_dir=backup_dir)
    assert backup_path.exists()
    check_conn = sqlite3.connect(str(backup_path))
    try:
        names = [r[0] for r in check_conn.execute("SELECT name FROM items").fetchall()]
        assert "みりん" in names
    finally:
        check_conn.close()
