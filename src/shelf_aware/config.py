from pydantic import ConfigDict, Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    model_config = ConfigDict(env_file=".env", extra="ignore")

    # --- Database & Storage ---
    DB_PATH: str = "data/inventory.db"

    # --- Local Embedding (ONNX Runtime Direct, PyTorch-free) ---
    EMBEDDING_MODEL: str = "Xenova/multilingual-e5-small"
    EMBEDDING_ONNX_FILE: str = "onnx/model_quantized.onnx"
    EMBEDDING_VERSION: str = "Xenova/multilingual-e5-small:int8-v1"
    EMBEDDING_DIM: int = 384
    EMBEDDING_THREADS: int = 2

    # --- Local SLM (llama-server: Siri intent, food classification, shelf-life extraction) ---
    LLM_API_BASE: str = Field(default="http://llm-server:8001/v1")
    LLM_API_KEY: str = "unused"
    LLM_MODEL: str = "gemma-2-2b-jpn-it-q2km.gguf"
    LLM_JSON_MODE: str = "auto"

    # --- Cloud Free VLM (Primary: NVIDIA NIM Free Developer Tier) ---
    VLM_API_BASE: str = Field(default="https://integrate.api.nvidia.com/v1")
    VLM_API_KEY: str = Field(default="")
    VLM_MODEL: str = Field(default="auto")
    VLM_MODEL_CANDIDATES: list[str] = Field(
        default_factory=lambda: [
            "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "google/gemma-3-12b-it",
            "moonshotai/kimi-k3.1-pro",
            "google/gemma-3-4b-it",
            "google/gemma-3-27b-it",
            "meta/llama-3.2-90b-vision-instruct",
            "meta/llama-3.2-11b-vision-instruct",
        ]
    )
    VLM_TIMEOUT_SEC: float = 45.0
    VLM_MAX_RETRIES: int = 1
    VLM_MODEL_CACHE_TTL_SEC: int = 86400
    VLM_DAILY_SOFT_LIMIT: int = 200

    # --- Optional Fallback VLM (e.g., OpenRouter :free) ---
    VLM_FALLBACK_API_BASE: str = Field(default="")
    VLM_FALLBACK_API_KEY: str = Field(default="")
    VLM_FALLBACK_MODEL: str = Field(default="")
    VLM_FALLBACK_DAILY_LIMIT: int = 45
    ALLOW_TRAINING_TIER_FALLBACK: bool = False

    # --- Media & Upload Guardrails ---
    UPLOAD_MAX_BYTES: int = 20 * 1024 * 1024  # 20MB
    PDF_MAX_PAGES: int = 3
    PDF_RENDER_DPI: int = 200

    # --- Tailscale / Public URL ---
    TS_DOMAIN: str = Field(default="")

    # --- External Integrations ---
    BRAVE_API_KEY: str = Field(default="")
    NOTION_API_KEY: str = Field(default="")
    NOTION_DATASOURCE_ID: str = Field(default="")
    NOTION_ITEM_PROPERTY_NAME: str = "Name"
    NOTION_CHECKBOX_PROPERTY_NAME: str = "購入済み"
    LANGFUSE_SECRET_KEY: str = Field(default="")
    LANGFUSE_PUBLIC_KEY: str = Field(default="")
    LANGFUSE_HOST: str = Field(default="https://cloud.langfuse.com")

    # --- Scheduler (Backfill & Daily Online Backup) ---
    BACKFILL_HOUR: int = 3
    BACKFILL_BATCH_SIZE: int = 5
    BACKFILL_TIMEZONE: str = "Asia/Tokyo"
    MAX_ESTIMATION_ATTEMPTS: int = 3
    BACKUP_HOUR: int = 3
    BACKUP_MINUTE: int = 30
    BACKUP_RETAIN_DAILY: int = 7
    BACKUP_RETAIN_WEEKLY: int = 4


settings = Settings()
