"""FastAPI entry point."""

from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from .uploads import router as upload_router


class HealthResponse(BaseModel):
    status: Literal["ok"]


app = FastAPI(title="Video Retrieval API")
app.include_router(upload_router)


@app.get("/health", summary="Check API liveness")
async def health() -> HealthResponse:
    return HealthResponse(status="ok")
