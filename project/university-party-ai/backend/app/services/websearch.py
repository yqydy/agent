"""Client for local open-websearch fallback service (127.0.0.1:8317)."""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import httpx

from .. import config


async def check_health() -> bool:
    """Return True if local open-websearch plugin is reachable."""
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get(f"{config.WEBSEARCH_URL}/health")
            return resp.status_code == 200
    except Exception:
        return False


async def search_web(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Query local open-websearch plugin and return sanitized references."""
    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.get(f"{config.WEBSEARCH_URL}/v1/search", params={"q": query})
            if resp.status_code >= 400:
                return []
            payload = resp.json()
    except Exception:
        return []

    rows = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    refs: list[dict[str, Any]] = []
    for row in rows[:limit]:
        if not isinstance(row, dict):
            continue
        url = str(row.get("url") or "").strip()
        title = str(row.get("title") or "").strip()
        snippet = str(row.get("snippet") or "").strip()
        if not (url and title and snippet):
            continue
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
            continue
        refs.append(
            {
                "source": "web",
                "knowledge_title": title[:300],
                "content": snippet[:3000],
                "url": url,
            }
        )
    return refs
