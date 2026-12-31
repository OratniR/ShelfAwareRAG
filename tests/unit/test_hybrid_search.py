"""Unit tests for 1-2 char Japanese lexical search, FTS5 trigram, RRF fusion, and annotation search."""

import numpy as np
import pytest

from shelf_aware.database import InventoryDAO


class FakeEmbeddingClient:
    version = "fake:v1"
    dim = 4

    def embed_query(self, text: str) -> np.ndarray:
        assert text is not None
        return self._vec(text)

    def embed_passages(self, texts):
        return np.vstack([self._vec(t) for t in texts])

    @staticmethod
    def _vec(text: str) -> np.ndarray:
        t = text.lower()
        if "しょうゆ" in t or "醤油" in t or "赤いキャップ" in t:
            v = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
        elif "ケーブル" in t or "充電器" in t:
            v = np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32)
        elif "パスポート" in t or "書類" in t:
            v = np.array([0.0, 0.0, 1.0, 0.0], dtype=np.float32)
        else:
            v = np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float32)
        return v / np.linalg.norm(v)


@pytest.fixture
def dao(tmp_path, monkeypatch):
    monkeypatch.setattr("shelf_aware.database.SQLITE_DB_PATH", tmp_path / "inventory.db")
    monkeypatch.setattr("shelf_aware.database.BACKUP_DIR", tmp_path / "backups")
    inst = InventoryDAO(use_embeddings=False)
    inst.embedding_client = FakeEmbeddingClient()
    inst.search_repo.embedding_client = inst.embedding_client
    yield inst
    inst.conn.close()


def test_one_and_two_char_japanese_queries_hit_reliably(dao):
    """F-06: 1-2 character Japanese staples ('塩', '酢', '醤油', '味噌') must hit top-1."""
    for name in ("塩", "酢", "米", "醤油", "味噌", "砂糖", "オリーブオイル"):
        dao.add_or_update_item(name, "キッチン")

    for q in ("塩", "酢", "米", "醤油", "味噌", "砂糖"):
        results = dao.search_repo.search(q)
        assert results, f"No results for short query '{q}'"
        assert results[0]["name"] == q


def test_semantic_and_visual_desc_rrf_search(dao):
    dao.add_or_update_item("醤油", "冷蔵庫", visual_desc="赤いキャップの透明ボトル", aliases=["しょうゆ"])
    dao.add_or_update_item("USB-Cケーブル", "デスク", visual_desc="黒い編み込みケーブル")

    res = dao.search_repo.search("赤いキャップ")
    assert res and res[0]["name"] == "醤油"

    res_hiragana = dao.search_repo.search("しょうゆ")
    assert res_hiragana and res_hiragana[0]["name"] == "醤油"


def test_manual_photo_annotation_is_searchable(dao):
    floor_id = dao.spatial.get_full_home_tree()["floors"][0]["id"]
    room = dao.spatial.create_room(floor_id, "書斎", "other")
    furn = dao.spatial.create_furniture(room["id"], "クローゼット", "closet")
    comp = furn["compartments"][0]

    snap = dao.spatial.create_snapshot(
        snapshot_id="snap-1",
        image_path="/tmp/s.webp",
        vlm_image_path="/tmp/sv.webp",
        thumb_path="/tmp/st.webp",
        orig_width_px=1000,
        orig_height_px=800,
        room_id=room["id"],
        furniture_id=furn["id"],
        compartment_id=comp["id"],
    )
    emb = dao.embedding_client.embed_passages(["冬物ケーブル箱"])[0].tobytes()
    dao.spatial.add_annotation(
        snap["id"],
        label_text="冬物ケーブル箱",
        geometry={"xmin": 0.1, "ymin": 0.2, "xmax": 0.4, "ymax": 0.5},
        embedding=emb,
        embedding_version="fake:v1",
    )

    hits = dao.search_repo.search("ケーブル")
    assert any(h["result_type"] == "annotation" and h["name"] == "冬物ケーブル箱" for h in hits)
