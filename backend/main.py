
"""FastAPI application entrypoint. Run with: uvicorn main:app --reload"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.bills import router as bills_router
from api.letters import router as letters_router
from api.routing import router as routing_router
from api.history import router as history_router
from api.pipeline import router as pipeline_router
from config import settings
from db import init_db
from services.upload_store import purge_stale_uploads


def _allowed_origins() -> list[str]:
    """FRONTEND_ORIGIN may list several origins, comma separated (the deployed
    site and localhost, for example)."""
    return [o.strip() for o in settings.frontend_origin.split(",") if o.strip()]


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not settings.google_api_key:
        logging.getLogger(__name__).warning(
            "GOOGLE_API_KEY is not set: bills cannot be read until it is (see .env.example)."
        )
    init_db()
    purge_stale_uploads()  # images left over from before a restart
    yield


app = FastAPI(title="BillWakeel API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(bills_router)
app.include_router(letters_router)
app.include_router(routing_router)
app.include_router(history_router)
app.include_router(pipeline_router)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"], summary="Is the server configured to read bills?")
async def health_ready():
    """For a deployment's readiness check. Reports whether a model key is set, never the key."""
    return {
        "status": "ok",
        "model": settings.gemini_model,
        "model_key_configured": bool(settings.google_api_key),
    }
