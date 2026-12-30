# src/shelf_aware/database.py
import logging
import sqlite3
from datetime import datetime
from typing import Dict, List, Optional

import chromadb
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings
from sentence_transformers import SentenceTransformer

from shelf_aware.config import settings
from shelf_aware.constants import (
    CHROMA_COLLECTION_NAME,
    CHROMA_DB_DIR,
    SQLITE_DB_PATH,
    STATUS_ESTIMATED,
    STATUS_FAILED,
    STATUS_NON_FOOD,
    STATUS_UNPROCESSED,
)

logger = logging.getLogger(__name__)


class ChromaEmbeddingWrapper(EmbeddingFunction):
    """
    SentenceTransformerをChromaDBで使えるようにするラッパー。
    config.pyで定義されたモデルを使用する。
    """

    def __init__(self, model_name: str):
        # ここで intfloat/multilingual-e5-small がロードされます
        self.model = SentenceTransformer(model_name)

    def __call__(self, input: Documents) -> Embeddings:
        # テキストリストをベクトルリストに変換
        return self.model.encode(input).tolist()


class InventoryDAO:
    def __init__(self, use_chroma: bool = True):
        self.conn = sqlite3.connect(str(SQLITE_DB_PATH), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row

        # 複数コンテナ(rag-api, dashboard)からの同時アクセスを安全にする設定
        self.conn.execute("PRAGMA journal_mode=WAL;")  # WALモードで並行読み書きを許可
        self.conn.execute("PRAGMA busy_timeout=5000;")  # ロック競合時に5秒待機してリトライ

        # テーブル作成とスキーマ更新を初期化時に実行
        self._create_table()
        self._migrate_schema()

        # ChromaDB初期化 (dashboardなど不要なコンテナではスキップ)
        self.collection = None
        if use_chroma:
            self.chroma_client = chromadb.PersistentClient(path=str(CHROMA_DB_DIR))
            # 設定ファイル(settings)からモデル名を取得して初期化
            self.embedding_fn = ChromaEmbeddingWrapper(settings.EMBEDDING_MODEL)

            # embedding_functionを明示的に渡すことで、デフォルト(MiniLM)のDLを防ぐ
            self.collection = self.chroma_client.get_or_create_collection(
                name=CHROMA_COLLECTION_NAME, embedding_function=self.embedding_fn
            )

    def _create_table(self):
        """新規作成用"""
        with self.conn:
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS items (
                    id TEXT PRIMARY KEY,
                    location TEXT NOT NULL,
                    updated_at TIMESTAMP NOT NULL,
                    created_at TIMESTAMP,           -- 初回登録日時（更新しても変わらない）
                    expiry_date TEXT,               -- 推定された賞味期限 (YYYY-MM-DD)
                    is_estimated INTEGER DEFAULT 0, -- 0:未処理 1:推定済 2:対象外 3:失敗
                    attempt_count INTEGER DEFAULT 0,-- 推定を試行した回数（失敗の再試行上限に使う）
                    last_error TEXT,                -- 直近の失敗理由
                    last_attempted_at TIMESTAMP     -- 直近の推定試行時刻
                )
            """)
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS api_usage (
                    period TEXT PRIMARY KEY,  -- 'YYYY-MM' 形式
                    service TEXT NOT NULL,    -- 'brave_search' 等
                    count INTEGER DEFAULT 0,
                    updated_at TIMESTAMP
                )
            """)
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS pending_chroma_deletions (
                    item_id TEXT PRIMARY KEY,
                    created_at TIMESTAMP NOT NULL
                )
            """)

    def _migrate_schema(self):
        """
        [Schema Migration]
        既存のDBに対して、足りないカラムがあればALTER TABLEで追加する。
        これにより、既存データを消さずに機能拡張が可能。
        """
        cursor = self.conn.execute("PRAGMA table_info(items)")
        columns = [row["name"] for row in cursor.fetchall()]

        with self.conn:
            if "expiry_date" not in columns:
                self.conn.execute("ALTER TABLE items ADD COLUMN expiry_date TEXT")
            if "is_estimated" not in columns:
                self.conn.execute("ALTER TABLE items ADD COLUMN is_estimated INTEGER DEFAULT 0")
            # --- 失敗の可視化と再試行のためのカラム ---
            if "attempt_count" not in columns:
                self.conn.execute("ALTER TABLE items ADD COLUMN attempt_count INTEGER DEFAULT 0")
            if "last_error" not in columns:
                self.conn.execute("ALTER TABLE items ADD COLUMN last_error TEXT")
            if "last_attempted_at" not in columns:
                self.conn.execute("ALTER TABLE items ADD COLUMN last_attempted_at TIMESTAMP")
            # --- 登録日（updated_at は「最終更新」なので、登録日は別に持つ）---
            if "created_at" not in columns:
                self.conn.execute("ALTER TABLE items ADD COLUMN created_at TIMESTAMP")
                # 既存行の初回登録日時は残っていないため、最終更新日時で代用する
                self.conn.execute("UPDATE items SET created_at = updated_at WHERE created_at IS NULL")

    def update_expiry(self, item_id: str, expiry_date: str, is_estimated: bool = True):
        """
        [New] 賞味期限情報の更新。試行回数・最終試行時刻も併せて更新する。
        """
        with self.conn:
            self.conn.execute(
                """
                UPDATE items
                SET expiry_date = ?, is_estimated = ?,
                    attempt_count = attempt_count + 1,
                    last_attempted_at = ?, last_error = NULL
                WHERE id = ?
            """,
                (
                    expiry_date,
                    STATUS_ESTIMATED if is_estimated else STATUS_UNPROCESSED,
                    datetime.now().isoformat(),
                    item_id,
                ),
            )

    def add_or_update_item(self, name: str, location: str):
        """
        アイテムの追加または場所の更新。

        再登録は「新しく買った在庫」として扱い、賞味期限を推定し直す
        （推定状態と賞味期限をリセットする。推定は呼び出し側がすぐ実行する）。
        created_at（初回登録日時）は変更しない。
        """
        now = datetime.now().isoformat()

        # 1. SQLite: 場所と更新日時をUPSERTする
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO items (id, location, updated_at, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    location = excluded.location,
                    updated_at = excluded.updated_at,
                    -- 再登録 = 在庫の入れ替え。古い賞味期限を残すと
                    -- 「登録日より前に賞味期限がくる」状態になるため再推定する
                    expiry_date = NULL,
                    is_estimated = ?,
                    attempt_count = 0,
                    last_error = NULL
            """,
                (name, location, now, now, STATUS_UNPROCESSED),
            )

        # 2. ChromaDB: ID(name)で上書き
        if self.collection is not None:
            self.collection.upsert(
                ids=[name],
                metadatas=[{"location": location, "updated_at": now}],
                documents=[f"{name}は{location}にある"],
            )

    def get_item(self, item_id: str) -> Optional[Dict]:
        """1件取得（推定済みかどうかの判定などに使う）"""
        cursor = self.conn.execute("SELECT * FROM items WHERE id = ?", (item_id,))
        row = cursor.fetchone()
        return dict(row) if row else None

    def get_all_items(self, sort_by_date: bool = True):
        """ダッシュボード用の全件取得 (SQLiteから高速取得)"""
        order = "DESC" if sort_by_date else "ASC"
        cursor = self.conn.execute(f"SELECT * FROM items ORDER BY updated_at {order}")
        return [dict(row) for row in cursor.fetchall()]

    def delete_item(self, item_id: str):
        """両方のDBから削除 (一貫性を維持) - ダッシュボード等の同期処理用"""
        self.delete_item_from_sqlite(item_id)
        if self.collection is not None:
            self.delete_item_from_chroma(item_id)
        else:
            # ChromaDB未接続時はpendingに追加し、rag-api起動時にリトライ
            self.add_pending_deletion(item_id)

    def delete_item_from_sqlite(self, item_id: str):
        """SQLiteからのみ削除 (高速・同期処理向け)"""
        with self.conn:
            self.conn.execute("DELETE FROM items WHERE id = ?", (item_id,))

    def delete_item_from_chroma(self, item_id: str):
        """ChromaDBからのみ削除 (バックグラウンド処理向け)"""
        if self.collection is not None:
            self.collection.delete(ids=[item_id])

    def add_pending_deletion(self, item_id: str):
        """ChromaDB削除のpendingレコードを追加"""
        now = datetime.now().isoformat()
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO pending_chroma_deletions (item_id, created_at) VALUES (?, ?)",
                (item_id, now),
            )

    def remove_pending_deletion(self, item_id: str):
        """ChromaDB削除成功後にpendingレコードを削除"""
        with self.conn:
            self.conn.execute("DELETE FROM pending_chroma_deletions WHERE item_id = ?", (item_id,))

    def get_pending_deletions(self) -> List[str]:
        """未処理のChromaDB削除対象を全件取得"""
        cursor = self.conn.execute("SELECT item_id FROM pending_chroma_deletions")
        return [row["item_id"] for row in cursor.fetchall()]

    def delete_item_from_chroma_with_cleanup(self, item_id: str):
        """ChromaDB削除 + pending解消 (BackgroundTask用)"""
        if self.collection is None:
            return
        try:
            self.collection.delete(ids=[item_id])
            self.remove_pending_deletion(item_id)
            logger.info(f"ChromaDB delete complete for '{item_id}'")
        except Exception as e:
            logger.error(f"ChromaDB delete failed for '{item_id}', will retry on next startup: {e}")

    def process_pending_deletions(self) -> int:
        """未処理の削除を一括リトライ（起動時に呼ぶ）"""
        pending = self.get_pending_deletions()
        if not pending:
            return 0
        logger.info(f"🔄 Retrying {len(pending)} pending ChromaDB deletions: {pending}")
        success_count = 0
        for item_id in pending:
            try:
                self.collection.delete(ids=[item_id])
                self.remove_pending_deletion(item_id)
                success_count += 1
                logger.info(f"  ✅ Retry success: '{item_id}'")
            except Exception as e:
                logger.error(f"  ❌ Retry failed: '{item_id}': {e}")
        return success_count

    def sync_existing_chroma_data(self):
        """【重要】既存のChromaDBデータをSQLiteにインポートする一回限りのスクリプト"""
        # 既存のデータを取得
        # existing_data = self.collection.get()
        # # ID, Metadatas, DocumentsをループしてSQLiteにINSERT... (後述)
        pass

    def check_and_increment_usage(self, service_name: str, limit: int) -> bool:
        """
        指定したサービスの今月の使用回数をチェックし、上限未満ならインクリメントする。
        Return: True(実行可), False(上限到達)
        """
        current_month = datetime.now().strftime("%Y-%m")
        key = f"{service_name}:{current_month}"

        with self.conn:
            # 現在のカウントを取得（なければ作成）
            cursor = self.conn.execute("SELECT count FROM api_usage WHERE period = ?", (key,))
            row = cursor.fetchone()

            if row:
                current_count = row["count"]
            else:
                current_count = 0
                self.conn.execute(
                    "INSERT INTO api_usage (period, service, count, updated_at) VALUES (?, ?, 0, ?)",
                    (key, service_name, datetime.now()),
                )

            # 上限チェック
            if current_count >= limit:
                return False

            # インクリメント
            self.conn.execute(
                "UPDATE api_usage SET count = count + 1, updated_at = ? WHERE period = ?", (datetime.now(), key)
            )
            return True

    def get_current_usage(self, service_name: str) -> int:
        """現在の使用回数を確認（ログ用）"""
        current_month = datetime.now().strftime("%Y-%m")
        key = f"{service_name}:{current_month}"
        cursor = self.conn.execute("SELECT count FROM api_usage WHERE period = ?", (key,))
        row = cursor.fetchone()
        return row["count"] if row else 0

    def get_items_for_backfill(self, limit: int = 5, max_attempts: int = 3) -> List[Dict]:
        """
        推定がまだ確定していないアイテムを取得する。

        対象は 未処理(0) と 失敗(3)。失敗は max_attempts 回まで再試行する
        （無限リトライでBraveのクォータを浪費しないための上限）。
        未処理を優先し、その後は試行回数の少ない順に処理する。
        """
        cursor = self.conn.execute(
            """
            SELECT * FROM items
            WHERE is_estimated IN (?, ?) AND attempt_count < ?
            ORDER BY is_estimated ASC, attempt_count ASC, updated_at DESC
            LIMIT ?
        """,
            (STATUS_UNPROCESSED, STATUS_FAILED, max_attempts, limit),
        )
        return [dict(row) for row in cursor.fetchall()]

    def mark_as_non_food(self, item_id: str):
        """
        「推定したけど食品じゃなかった」としてマークする。
        is_estimated = 2 (対象外) とする。
        """
        with self.conn:
            self.conn.execute(
                """
                UPDATE items
                SET is_estimated = ?, attempt_count = attempt_count + 1,
                    last_attempted_at = ?, last_error = NULL
                WHERE id = ?
            """,
                (STATUS_NON_FOOD, datetime.now().isoformat(), item_id),
            )

    def mark_estimation_failed(self, item_id: str, error: str):
        """
        推定に失敗したことを記録する (is_estimated = 3)。

        「未処理のまま何も起きない」状態をなくすためのステータス。
        ダッシュボードに ⚠️失敗 として表示され、attempt_count が上限に達するまで
        日次バックフィルが再試行する。
        """
        with self.conn:
            self.conn.execute(
                """
                UPDATE items
                SET is_estimated = ?, attempt_count = attempt_count + 1,
                    last_attempted_at = ?, last_error = ?
                WHERE id = ?
            """,
                (STATUS_FAILED, datetime.now().isoformat(), (error or "")[:200], item_id),
            )

    def update_item_state(self, item_id: str, expiry_date: Optional[str], is_estimated: int):
        """
        ダッシュボードからの手動編集用。
        指定されたIDの賞味期限とステータスだけを安全に更新する。
        """
        # 現在時刻
        now = datetime.now().isoformat()

        with self.conn:
            if is_estimated == STATUS_UNPROCESSED:
                # 手動で「未処理」に戻したときは再試行カウンタもリセットして
                # バックフィルの対象に戻す（そうしないと試行上限に達した行を再実行できない）
                self.conn.execute(
                    """
                    UPDATE items
                    SET expiry_date = ?, is_estimated = ?, updated_at = ?,
                        attempt_count = 0, last_error = NULL
                    WHERE id = ?
                      AND (expiry_date IS NOT ? OR is_estimated IS NOT ?)
                """,
                    (expiry_date, is_estimated, now, item_id, expiry_date, is_estimated),
                )
            else:
                # 変更が無い行の updated_at は書き換えない。
                # （ダッシュボードの保存は全行に対して呼ばれるため、無条件に更新すると
                #   「登録日」と賞味期限の前後関係が分からなくなる）
                self.conn.execute(
                    """
                    UPDATE items
                    SET expiry_date = ?, is_estimated = ?, updated_at = ?
                    WHERE id = ?
                      AND (expiry_date IS NOT ? OR is_estimated IS NOT ?)
                """,
                    (expiry_date, is_estimated, now, item_id, expiry_date, is_estimated),
                )

            # ChromaDB側のメタデータも更新（整合性維持のため）
            # データがない場合のエラーを避けるため、try-exceptなどはあえて入れず、
            # IDが存在すれば更新、なければ無視されるupsertを利用しても良いが、
            # ここではシンプルにSQLiteマスターで運用し、検索用indexの更新は必須ではない（検索対象はテキストなので）
            # 必要であれば以下を追加：
            if self.collection is not None:
                try:
                    self.collection.update(ids=[item_id], metadatas=[{"updated_at": now}])

                except Exception as e:
                    print(e)
                    pass

    def reset_all_locations(self, placeholder: str = "未設定") -> int:
        """全アイテムの位置情報のみリセットし、賞味期限関連カラムは保持する"""
        now = datetime.now().isoformat()

        # 1. SQLite: location と updated_at のみ更新（expiry_date 等は維持）
        with self.conn:
            cursor = self.conn.execute(
                "UPDATE items SET location = ?, updated_at = ?",
                (placeholder, now),
            )
            updated_count = cursor.rowcount
            # ChromaDBを全消去するため、未処理の削除キューもクリア
            self.conn.execute("DELETE FROM pending_chroma_deletions")

        # 2. ChromaDB: コレクションを削除して空で再作成
        if self.collection is not None:
            self.chroma_client.delete_collection(name=CHROMA_COLLECTION_NAME)
            self.collection = self.chroma_client.get_or_create_collection(
                name=CHROMA_COLLECTION_NAME,
                embedding_function=self.embedding_fn,
            )

        return updated_count
