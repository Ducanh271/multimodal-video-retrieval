"""FastAPI entry point."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from os import environ
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from .database_safety import check_development_endpoint
from .runtime_privileges import audited_development_connection
from .upload_settings import upload_max_bytes
from .uploads import router as upload_router


class HealthResponse(BaseModel):
    status: Literal["ok"]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    development = environ.get("VIDEO_RETRIEVAL_DB_MODE", "development") == "development"
    if development:
        check_development_endpoint(environ)
    app.state.upload_max_bytes = upload_max_bytes(environ.get("VIDEO_UPLOAD_MAX_BYTES"))
    if development:
        with audited_development_connection(environ.get("POSTGRES_PASSWORD")):
            pass
    yield


app = FastAPI(title="Video Retrieval API", lifespan=lifespan)
app.include_router(upload_router)


@app.get("/health", summary="Check API liveness")
async def health() -> HealthResponse:
    return HealthResponse(status="ok")
