"""FastAPI application entrypoint with local loopback security and SPA hosting."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config, db
from .routers import chat, chunks, documents, graph, images, kbs, models, retrieve, system, wiki
from .services import ingest_worker, model_client


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    ingest_worker.mark_interrupted_jobs_failed()
    async with model_client.connection_pools():
        with db.reader_pool():
            yield


app = FastAPI(title="高校党建知识库", lifespan=lifespan)


@app.middleware("http")
async def local_origin_guard(request: Request, call_next):
    testing = os.environ.get("PARTY_AI_TESTING") == "1"
    if not testing:
        host = (request.headers.get("host") or "").lower()
        allowed_hosts = {f"127.0.0.1:{config.PORT}", f"localhost:{config.PORT}"}
        if host and host not in allowed_hosts:
            return JSONResponse({"detail": "禁止访问非本机回环地址。"}, status_code=403)
        origin = (request.headers.get("origin") or "").lower()
        allowed_origins = {f"http://127.0.0.1:{config.PORT}", f"http://localhost:{config.PORT}"}
        if origin and origin not in allowed_origins:
            return JSONResponse({"detail": "禁止跨源请求。"}, status_code=403)
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    return response


app.include_router(system.router)
app.include_router(models.router)
app.include_router(kbs.router)
app.include_router(documents.router)
app.include_router(chunks.router)
app.include_router(retrieve.router)
app.include_router(wiki.router)
app.include_router(graph.router)
app.include_router(images.router)
app.include_router(chat.router)

if (config.FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(config.FRONTEND_DIST / "assets")), name="assets")


@app.get("/{full_path:path}")
async def serve_spa(full_path: str):
    if full_path.startswith("api/"):
        return JSONResponse({"detail": "接口不存在。"}, status_code=404)
    dist = config.FRONTEND_DIST.resolve()
    index = dist / "index.html"
    if not index.is_file():
        return JSONResponse({"detail": "前端尚未构建，请先在 frontend 目录运行 npm run build。"}, status_code=503)
    if full_path:
        candidate = (dist / full_path).resolve()
        if dist in candidate.parents and candidate.is_file():
            return FileResponse(str(candidate))
    return FileResponse(str(index), headers={"Cache-Control": "no-store"})
