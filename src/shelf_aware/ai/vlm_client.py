"""OpenAI-compatible Free VLM multi-provider client (NVIDIA NIM primary + opt-in fallbacks).

Features:
- 24h cached /v1/models catalog discovery (auto-selects highest-priority active vision model).
- Temperature=0.0 deterministic output + Markdown fence stripping + 1 self-correction retry on JSON/schema error.
- Privacy guardrails: blocks training-tier endpoints (e.g. Google AI Studio free) unless explicitly opted-in,
  and sends OpenRouter `provider.data_collection = 'deny'` when OpenRouter is used as fallback.
- Daily quota tracking via InventoryDAO.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

import httpx
from openai import OpenAI
from PIL import Image
from pydantic import BaseModel, ValidationError

from shelf_aware.config import settings

if TYPE_CHECKING:
    from shelf_aware.database import InventoryDAO

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

VISION_KEYWORDS = ("vision", "-vl", "vl-", "kimi", "gemma-3", "gemma-4", "omni", "phi-3", "phi-4", "pixtral")
EXCLUDED_KEYWORDS = ("embed", "guard", "decision", "rerank", "reward")
TRAINING_TIER_HOSTS = ("generativelanguage.googleapis.com",)
_FENCE_RE = re.compile(r"```(?:json)?", re.IGNORECASE)
DEFAULT_VLM_MAX_IMAGE_BYTES = 170_000
DEFAULT_RETRY_BACKOFF_SEC: tuple[float, ...] = (2.0, 5.0, 10.0)


def encode_vlm_jpeg_data_uri(image_path: Path, max_bytes: int = DEFAULT_VLM_MAX_IMAGE_BYTES) -> str:
    """Convert EXIF-stripped image to JPEG <= max_bytes (aspect-ratio preserved) for NVIDIA NIM compatibility."""
    with Image.open(image_path) as src:
        img = src.convert("RGB")
        # Rebuild pixel-only image to guarantee zero EXIF/metadata
        clean = Image.new("RGB", img.size)
        clean.paste(img)

    best_bytes = b""
    cur = clean
    for _ in range(4):
        for quality in (82, 72, 62, 52):
            buf = io.BytesIO()
            cur.save(buf, format="JPEG", quality=quality, optimize=True)
            best_bytes = buf.getvalue()
            if len(best_bytes) <= max_bytes:
                b64 = base64.b64encode(best_bytes).decode("ascii")
                return f"data:image/jpeg;base64,{b64}"
        w, h = cur.size
        if max(w, h) <= 512:
            break
        cur = cur.resize((max(1, int(w * 0.8)), max(1, int(h * 0.8))), Image.Resampling.LANCZOS)

    b64 = base64.b64encode(best_bytes).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def is_retryable_api_error(err: Exception) -> bool:
    status_code = getattr(err, "status_code", None)
    if status_code in (429, 500, 502, 503, 504):
        return True
    msg = str(err).lower()
    return any(
        token in msg
        for token in ("503", "429", "temporarily unavailable", "rate limit", "timed out", "connection error")
    )


class VLMError(RuntimeError):
    """Raised when VLM inference fails or quota/config prevents execution."""


def is_vision_model_id(model_id: str) -> bool:
    low = model_id.lower()
    if any(x in low for x in EXCLUDED_KEYWORDS):
        return False
    return any(k in low for k in VISION_KEYWORDS)


def extract_json_dict(raw: str) -> dict[str, Any] | None:
    if not raw or not raw.strip():
        return None
    text = _FENCE_RE.sub("", raw).strip()
    candidates = [text]
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except (json.JSONDecodeError, TypeError):
            continue
    return None


class VLMClient:
    def __init__(
        self,
        dao: "InventoryDAO | None" = None,
        retry_backoff_sec: tuple[float, ...] = DEFAULT_RETRY_BACKOFF_SEC,
    ):
        self.dao = dao
        self.retry_backoff_sec = retry_backoff_sec
        self._cached_models: list[str] = []
        self._cache_expires_at: float = 0.0
        self._resolved_model: str | None = None

    def is_configured(self) -> bool:
        return bool(settings.VLM_API_KEY.strip()) or bool(settings.VLM_FALLBACK_API_KEY.strip())

    def _is_training_tier_blocked(self, api_base: str) -> bool:
        if settings.ALLOW_TRAINING_TIER_FALLBACK:
            return False
        low = api_base.lower()
        return any(host in low for host in TRAINING_TIER_HOSTS)

    def fetch_available_models(self, force_refresh: bool = False) -> list[str]:
        now = time.monotonic()
        if not force_refresh and self._cached_models and now < self._cache_expires_at:
            return self._cached_models

        url = f"{settings.VLM_API_BASE.rstrip('/')}/models"
        headers = {"Authorization": f"Bearer {settings.VLM_API_KEY}"} if settings.VLM_API_KEY else {}
        try:
            resp = httpx.get(url, headers=headers, timeout=12.0)
            resp.raise_for_status()
            data = resp.json().get("data", [])
            models = [m["id"] for m in data if isinstance(m, dict) and "id" in m]
            self._cached_models = models
            self._cache_expires_at = now + settings.VLM_MODEL_CACHE_TTL_SEC
            return models
        except Exception as e:
            logger.warning(f"Failed to fetch VLM model catalog from {url}: {e}")
            return self._cached_models

    def resolve_primary_model(self, force_refresh: bool = False) -> str:
        configured = settings.VLM_MODEL.strip()
        if configured and configured.lower() != "auto":
            return configured

        if not force_refresh and self._resolved_model and time.monotonic() < self._cache_expires_at:
            return self._resolved_model

        available = self.fetch_available_models(force_refresh=force_refresh)
        avail_set = set(available)
        for cand in settings.VLM_MODEL_CANDIDATES:
            if cand in avail_set:
                self._resolved_model = cand
                return cand
        for mid in available:
            if is_vision_model_id(mid):
                self._resolved_model = mid
                return mid
        # Fallback to first configured candidate if catalog unreachable
        return settings.VLM_MODEL_CANDIDATES[0]

    def get_status(self) -> dict[str, Any]:
        models = self.fetch_available_models()
        vision_models = [m for m in models if is_vision_model_id(m)]
        primary_usage = self.dao.get_current_usage("vlm_primary", period_type="day") if self.dao else 0
        fallback_usage = self.dao.get_current_usage("vlm_fallback", period_type="day") if self.dao else 0
        return {
            "primary_configured": bool(settings.VLM_API_KEY.strip()),
            "primary_api_base": settings.VLM_API_BASE,
            "active_model": self.resolve_primary_model() if models else settings.VLM_MODEL,
            "available_vision_models": vision_models[:20],
            "primary_daily_used": primary_usage,
            "primary_daily_limit": settings.VLM_DAILY_SOFT_LIMIT,
            "fallback_configured": bool(settings.VLM_FALLBACK_API_BASE and settings.VLM_FALLBACK_API_KEY),
            "fallback_model": settings.VLM_FALLBACK_MODEL or None,
            "fallback_daily_used": fallback_usage,
            "fallback_daily_limit": settings.VLM_FALLBACK_DAILY_LIMIT,
        }

    def _call_provider(
        self,
        *,
        api_base: str,
        api_key: str,
        model: str,
        messages: list[dict[str, Any]],
        max_tokens: int,
    ) -> str:
        if self._is_training_tier_blocked(api_base):
            raise VLMError("Training-tier free endpoint is disabled by ALLOW_TRAINING_TIER_FALLBACK=false.")

        client = OpenAI(
            api_key=api_key,
            base_url=api_base,
            timeout=settings.VLM_TIMEOUT_SEC,
            max_retries=0,
        )
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0.0,
            "max_tokens": max_tokens,
        }
        is_openrouter_free = model.endswith(":free") or model == "openrouter/free"
        if "openrouter.ai" in api_base.lower() and not is_openrouter_free and not settings.ALLOW_TRAINING_TIER_FALLBACK:
            kwargs["extra_body"] = {"provider": {"data_collection": "deny"}}

        resp = client.chat.completions.create(**kwargs)
        content = resp.choices[0].message.content
        if not content:
            raise VLMError("VLM returned empty content.")
        return content

    def generate_structured(
        self,
        *,
        prompt: str,
        image_path: Path,
        schema: type[T],
        max_tokens: int = 2048,
    ) -> tuple[T, str]:
        """Run vision inference with EXIF-free WebP image, validating against Pydantic schema.

        Returns (validated_model_instance, model_id_used).
        Includes 1 self-correction retry on schema failure and optional fallback provider on 429/5xx.
        """
        if not self.is_configured():
            raise VLMError("VLM_API_KEY is not configured. Use local-only mode or set VLM_API_KEY in .env.")

        data_uri = encode_vlm_jpeg_data_uri(image_path)

        base_messages: list[dict[str, Any]] = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": data_uri}},
                ],
            }
        ]

        providers: list[tuple[str, str, str, str, int]] = []
        if settings.VLM_API_KEY.strip():
            providers.append(
                (
                    "vlm_primary",
                    settings.VLM_API_BASE,
                    settings.VLM_API_KEY,
                    self.resolve_primary_model(),
                    settings.VLM_DAILY_SOFT_LIMIT,
                )
            )
        if settings.VLM_FALLBACK_API_BASE.strip() and settings.VLM_FALLBACK_API_KEY.strip():
            providers.append(
                (
                    "vlm_fallback",
                    settings.VLM_FALLBACK_API_BASE,
                    settings.VLM_FALLBACK_API_KEY,
                    settings.VLM_FALLBACK_MODEL or "nvidia/nemotron-3.5-super-vl:free",
                    settings.VLM_FALLBACK_DAILY_LIMIT,
                )
            )

        last_err: Exception | None = None
        for svc_name, api_base, api_key, model_id, daily_limit in providers:
            if self.dao and not self.dao.check_and_increment_usage(svc_name, daily_limit, period_type="day"):
                last_err = VLMError(f"Daily quota limit ({daily_limit}) reached for {svc_name}.")
                logger.warning(str(last_err))
                continue

            messages = list(base_messages)
            schema_attempts = 1 + max(0, settings.VLM_MAX_RETRIES)
            for attempt in range(schema_attempts):
                raw = ""
                api_succeeded = False
                for retry_idx in range(len(self.retry_backoff_sec) + 1):
                    try:
                        raw = self._call_provider(
                            api_base=api_base,
                            api_key=api_key,
                            model=model_id,
                            messages=messages,
                            max_tokens=max_tokens,
                        )
                        api_succeeded = True
                        break
                    except Exception as api_err:
                        last_err = api_err
                        if retry_idx < len(self.retry_backoff_sec) and is_retryable_api_error(api_err):
                            delay = self.retry_backoff_sec[retry_idx]
                            logger.warning(
                                f"VLM {svc_name} ({model_id}) transient error (attempt {retry_idx + 1}), "
                                f"retrying in {delay}s: {api_err}"
                            )
                            if delay > 0:
                                time.sleep(delay)
                            continue
                        logger.warning(f"VLM provider {svc_name} ({model_id}) failed: {api_err}")
                        break

                if not api_succeeded:
                    break

                try:
                    parsed = extract_json_dict(raw)
                    if parsed is None:
                        raise ValueError("Response did not contain a valid JSON object.")
                    validated = schema.model_validate(parsed)
                    return validated, model_id
                except (ValueError, ValidationError) as parse_err:
                    last_err = parse_err
                    if attempt < settings.VLM_MAX_RETRIES:
                        logger.warning(
                            f"VLM schema validation failed on attempt {attempt + 1}, retrying once: {parse_err}"
                        )
                        messages = [
                            *base_messages,
                            {"role": "assistant", "content": raw},
                            {
                                "role": "user",
                                "content": (
                                    f"前回の出力はJSONスキーマ検証に失敗しました({str(parse_err)[:200]})。"
                                    "説明やマークダウン記号を一切含めず、指定されたキー構造の有効なJSONオブジェクトのみを出力してください。"
                                ),
                            },
                        ]
                        continue
                    break

        raise VLMError(f"All VLM providers failed: {last_err}")
