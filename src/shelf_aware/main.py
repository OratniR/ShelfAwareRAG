import logging.config
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from langfuse import get_client, observe
from pydantic import BaseModel

from .api.items import router as items_router
from .api.photos import router as photos_router
from .api.spaces import router as spaces_router
from .constants import MEDIA_DIR
from .logging_config import LOGGING_CONFIG
from .rag_core import RAGService
from .scheduler import BackfillScheduler

logging.config.dictConfig(LOGGING_CONFIG)
logger = logging.getLogger(__name__)

app_state = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("--- ShelfAware v2.0 Application Starting Up ---")

    service = RAGService()
    app_state["rag_service"] = service
    app.state.rag_service = service

    # Re-index embeddings if model version changed or v1 items were just migrated
    if service.dao.needs_embedding_reindex():
        try:
            reindexed = service.dao.reindex_stale_embeddings()
            logger.info(f"Re-indexed {reindexed} items/annotations with {service.dao.embedding_client.version}")
        except Exception as e:
            logger.warning(f"Startup embedding re-index deferred (will retry later): {e}")

    try:
        backfill = BackfillScheduler(service.dao, service.estimator)
        backfill.start()
        app_state["backfill_scheduler"] = backfill
    except Exception as e:
        logger.error(f"Failed to start Scheduler: {e}", exc_info=True)

    logger.info("ShelfAware v2.0 is ready.")
    yield

    backfill = app_state.get("backfill_scheduler")
    if backfill is not None:
        backfill.shutdown()

    try:
        get_client().flush()
    except Exception:
        pass
    logger.info("--- ShelfAware v2.0 Application Shutting Down ---")


app = FastAPI(title="ShelfAware v2.0 Home Digital Twin API", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount EXIF-stripped WebP media store
app.mount("/media", StaticFiles(directory=str(MEDIA_DIR)), name="media")

# Register v2 Digital Twin API routers
app.include_router(spaces_router)
app.include_router(photos_router)
app.include_router(items_router)


def sanitize_dict_keys(d: dict) -> dict:
    return {k.strip(): v for k, v in d.items()}


@app.get("/")
async def read_root():
    return {"service": "ShelfAware", "version": "2.0.0", "status": "ok"}


class DispatchRequest(BaseModel):
    text: str


@app.post("/dispatch")
@observe()
async def handle_dispatch(request: DispatchRequest, background_tasks: BackgroundTasks):
    """Siri / iOS Shortcuts entrypoint (100% backward compatible with v1 `{"answer": ...}` contract)."""
    logger.info(f"Received dispatch request: '{request.text}'")
    service: RAGService = app_state["rag_service"]
    response_text = "すみません、エラーが発生しました。"
    extra: dict = {}

    try:
        raw_intent_data = service.classify_intent(request.text)
        intent_data = sanitize_dict_keys(raw_intent_data)
        intent = intent_data.get("intent")
        extra["intent"] = intent

        logger.info(f"Classified Intent: {intent}, Data: {intent_data}")

        if intent == "add":
            item_name = intent_data.get("item_name")
            location = intent_data.get("location")
            if item_name and location:
                res = service.add(item_name, location, background_tasks)
                loc_path = res["location_path"]
                response_text = f"{item_name}を{loc_path}にしまいました。"
                extra["item_id"] = res["item"]["id"]
                extra["location_path"] = loc_path
                extra["deep_link"] = f"/?focusItem={res['item']['id']}"
            else:
                response_text = "アイテム名か場所が聞き取れませんでした。"

        elif intent == "move":
            item_name = intent_data.get("item_name")
            location = intent_data.get("location")
            if item_name and location:
                res = service.move(item_name, location)
                if res:
                    loc_path = res["location_path"]
                    response_text = f"{item_name}を{loc_path}に移動しました。"
                    extra["item_id"] = res["item"]["id"]
                    extra["location_path"] = loc_path
                    extra["deep_link"] = f"/?focusItem={res['item']['id']}"
                else:
                    # Item not yet registered -> add it
                    res = service.add(item_name, location, background_tasks)
                    response_text = f"{item_name}を{res['location_path']}にしまいました。"
                    extra["item_id"] = res["item"]["id"]
                    extra["location_path"] = res["location_path"]
            else:
                response_text = "アイテム名か移動先が聞き取れませんでした。"

        elif intent == "delete":
            item_name = intent_data.get("item_name")
            if item_name:
                service.delete(item_name, background_tasks)
                response_text = f"{item_name}の削除を受け付けました。"
            else:
                response_text = "どのアイテムを削除するか分かりませんでした。"

        elif intent == "query":
            item_name = intent_data.get("item_name")
            if item_name:
                response_text, top_hit = service.ask(item_name)
                if top_hit:
                    extra["item_id"] = top_hit["id"]
                    extra["location_path"] = top_hit["location_path"]
                    extra["deep_link"] = f"/?focusItem={top_hit['id']}"
            else:
                response_text = "何を探しているか分かりませんでした。"

        elif intent == "unknown":
            response_text = "すみません、よくわかりませんでした。"

        else:
            logger.warning(f"Unexpected intent: {intent}")
            response_text = "すみません、意図が理解できませんでした。"

    except Exception as e:
        logger.error(f"Dispatch Error: {e}", exc_info=True)
        response_text = "内部エラーが発生しました。"

    return {"answer": response_text, **extra}
