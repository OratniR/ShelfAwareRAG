import json
import logging
from typing import Any

from fastapi import BackgroundTasks
from langfuse import get_client, observe
from langfuse.openai import OpenAI

from shelf_aware.ai.spatial_resolver import resolve_location_text
from shelf_aware.ai.vlm_client import VLMClient
from shelf_aware.estimation import (
    EstimationResult,
    ExpirationEstimator,
    apply_estimation_outcome,
    update_langfuse,
)

from . import prompts
from .config import settings
from .constants import STATUS_FINALIZED
from .database import InventoryDAO
from .notion_handler import NotionShoppingListClient

logger = logging.getLogger(__name__)


def extract_json_block(text: str) -> str | None:
    start_index = text.find("{")
    end_index = text.rfind("}")
    if start_index == -1 or end_index == -1 or end_index < start_index:
        logger.error(f"Could not find JSON block in LLM response: {text}")
        return None
    return text[start_index : end_index + 1]


def current_trace_id() -> str | None:
    try:
        return get_client().get_current_trace_id()
    except Exception:
        return None


# Local SLM client (llama-server)
llm_client = OpenAI(
    api_key=settings.LLM_API_KEY,
    base_url=settings.LLM_API_BASE,
)


@observe(name="run_estimation_task", capture_input=False, capture_output=False)
async def run_estimation_task(
    item_id: str,
    item_name: str,
    estimator: ExpirationEstimator,
    dao: InventoryDAO,
    dispatch_trace_id: str | None = None,
):
    """Run local-SLM + Brave shelf-life estimation and update SQLite."""
    logger.info(f"⏳ Estimating expiration for: {item_name} (id={item_id})")
    update_langfuse("span", input={"item_id": item_id, "item_name": item_name, "dispatch_trace_id": dispatch_trace_id})

    try:
        current = dao.get_item(item_id)
        if current and current.get("is_estimated") in STATUS_FINALIZED:
            logger.info(f"⏭️ Already finalized (status={current['is_estimated']}): {item_name}")
            update_langfuse("span", output={"status": "already_finalized", "is_estimated": current["is_estimated"]})
            return

        outcome = await estimator.estimate_expiration(item_name, dao)
        apply_estimation_outcome(dao, item_id, outcome)

        update_langfuse("span", output=outcome.as_dict())
        if outcome.status == EstimationResult.ERROR:
            update_langfuse("span", level="ERROR", status_message=(outcome.reason or "estimation_error")[:300])

    except Exception as e:
        logger.error(f"❌ Estimation task failed for {item_name}: {e}", exc_info=True)
        update_langfuse("span", level="ERROR", status_message=str(e)[:300])


class RAGService:
    def __init__(self, use_embeddings: bool = True):
        self.dao = InventoryDAO(use_embeddings=use_embeddings)
        self.list_client = NotionShoppingListClient()
        self.estimator = ExpirationEstimator()
        self.vlm_client = VLMClient(dao=self.dao)
        logger.info("RAGService v2 initialized with SQLite Spatial/RRF DAO, Local SLM Estimator, and Free VLM Client.")

    @observe()
    def classify_intent(self, text: str) -> dict[str, Any]:
        """Classify user intent via local SLM (llama-server)."""
        logger.debug(f"Classifying intent for: '{text}'")
        combined_prompt = f"{prompts.INTENT_CLASSIFICATION_SYSTEM_PROMPT}\n\n---\n\nユーザーの発言:\n{text}"

        try:
            response = llm_client.chat.completions.create(
                model=settings.LLM_MODEL,
                response_format={"type": "json_object"},
                messages=[{"role": "user", "content": combined_prompt}],
                temperature=0.1,
                max_tokens=48,
            )
            raw_response_text = response.choices[0].message.content or ""
            json_block = extract_json_block(raw_response_text)
            if not json_block:
                return {"intent": "unknown", "item_name": "unknown"}
            return json.loads(json_block)
        except Exception as e:
            logger.error(f"Intent classification failed: {e}", exc_info=True)
            return {"intent": "unknown", "item_name": "unknown"}

    @observe()
    def add(self, item_name: str, location: str, background_tasks: BackgroundTasks) -> dict[str, Any]:
        """Add/update item with spatial entity resolution, Notion sync, and local shelf-life estimation."""
        match = resolve_location_text(self.dao.conn, location)
        item = self.dao.add_or_update_item(
            item_name,
            location,
            room_id=match.room_id,
            furniture_id=match.furniture_id,
            compartment_id=match.compartment_id,
        )

        if self.list_client.is_active():
            background_tasks.add_task(self.list_client.remove_item, item_name)

        background_tasks.add_task(
            run_estimation_task,
            item["id"],
            item["name"],
            self.estimator,
            self.dao,
            current_trace_id(),
        )
        return {"item": item, "location_path": match.matched_path}

    @observe()
    def move(self, item_name: str, location: str) -> dict[str, Any] | None:
        """Move item to a new spatial location without resetting expiry."""
        match = resolve_location_text(self.dao.conn, location)
        moved = self.dao.move_item(
            item_name,
            location=location,
            room_id=match.room_id,
            furniture_id=match.furniture_id,
            compartment_id=match.compartment_id,
        )
        if not moved:
            return None
        return {"item": moved, "location_path": match.matched_path}

    @observe()
    def delete(self, item_name: str, background_tasks: BackgroundTasks) -> dict[str, Any] | None:
        """Delete item from SQLite and sync Notion shopping list."""
        deleted = self.dao.delete_item(item_name)
        if self.list_client.is_active():
            try:
                background_tasks.add_task(self.list_client.add_item, item_name)
            except Exception as e:
                logger.error(f"Error scheduling Notion addition: {e}")
        return deleted

    @observe()
    def ask(self, item_name: str) -> tuple[str, dict[str, Any] | None]:
        """Hybrid search (1-2 char lexical + FTS5 trigram + ONNX vector RRF) for Siri."""
        hits = self.dao.search_repo.search(item_name, limit=3)
        if not hits:
            return f"「{item_name}」に関する情報は見つかりませんでした。", None

        top = hits[0]
        loc_path = top["location_path"]
        qty = int(top.get("quantity") or 1)
        qty_str = f"（{qty}{top.get('quantity_unit') or '個'}）" if qty > 1 else ""
        expiry_str = f" 期限は{top['expiry_date']}です。" if top.get("expiry_date") else ""
        answer = f"「{top['name']}」{qty_str}は{loc_path}にあります。{expiry_str}"
        return answer, top
