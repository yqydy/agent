"""System health router."""
from __future__ import annotations

from fastapi import APIRouter

from ..services import websearch

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
async def health():
    ws_ok = await websearch.check_health()
    return {
        "status": "ok",
        "service": "university-party-ai",
        "websearch_online": ws_ok,
    }
