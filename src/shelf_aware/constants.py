import datetime as dt
from pathlib import Path

# 日本標準時（tzdata 非依存の固定オフセット +09:00）
JST = dt.timezone(dt.timedelta(hours=9), "JST")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SIMILARITY_THRESHOLD = 0.72  # Dense vector similarity floor

# データディレクトリ設定
DATA_DIR = PROJECT_ROOT / "data"
SQLITE_DB_PATH = DATA_DIR / "inventory.db"
CHROMA_DB_DIR = DATA_DIR / "chroma_db"  # legacy reference (migrated into SQLite)
MEDIA_DIR = DATA_DIR / "media"
FLOORPLANS_DIR = MEDIA_DIR / "floorplans"
SNAPSHOTS_DIR = MEDIA_DIR / "snapshots"
CROPS_DIR = MEDIA_DIR / "crops"
BACKUP_DIR = DATA_DIR / "backups"
EMBEDDING_CACHE_DIR = DATA_DIR / "models" / "embeddings"

CHROMA_COLLECTION_NAME = "inventory"

for _d in (DATA_DIR, MEDIA_DIR, FLOORPLANS_DIR, SNAPSHOTS_DIR, CROPS_DIR, BACKUP_DIR, EMBEDDING_CACHE_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# --- Brave Search Exclusions ---
EXCLUDED_DOMAINS = [
    "chiebukuro.yahoo.co.jp",
    "okwave.jp",
    "oshiete.goo.ne.jp",
    "detail.chiebukuro.yahoo.co.jp",
    "komachi.yomiuri.co.jp",
]

# --- 賞味期限推定ステータス (items.is_estimated) ---
# 0: 未処理 / 1: 推定済 / 2: 対象外(食品ではない) / 3: 失敗(要再試行) / 4: 手動・写真OCR確定
STATUS_UNPROCESSED = 0
STATUS_ESTIMATED = 1
STATUS_NON_FOOD = 2
STATUS_FAILED = 3
STATUS_MANUAL_OR_OCR = 4

STATUS_LABELS = {
    STATUS_UNPROCESSED: "🕒 未処理",
    STATUS_ESTIMATED: "✅ 推定済",
    STATUS_NON_FOOD: "🚫 対象外",
    STATUS_FAILED: "⚠️ 失敗",
    STATUS_MANUAL_OR_OCR: "📷 確定済",
}

STATUS_FINALIZED = (STATUS_ESTIMATED, STATUS_NON_FOOD, STATUS_MANUAL_OR_OCR)

# --- 期限種別 (items.expiry_kind) ---
EXPIRY_BEST_BEFORE = "best_before"  # 賞味期限（品質）
EXPIRY_USE_BY = "use_by"  # 消費期限（安全性・厳格アラート）
EXPIRY_UNKNOWN = "unknown"  # 種別不明
