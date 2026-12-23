"""FastAPI entry point."""

from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: Literal["ok"]


app = FastAPI(title="Video Retrieval API")


@app.get("/health", summary="Check API liveness")
async def health() -> HealthResponse:
    return HealthResponse(status="ok")
