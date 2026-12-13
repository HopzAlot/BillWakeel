
"""FastAPI application entrypoint. Run with: uvicorn main:app --reload"""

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


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    purge_stale_uploads()  # images left over from before a restart
    yield


app = FastAPI(title="BillWakeel API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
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
