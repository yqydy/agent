"""System health, initialization readiness check, and live chunking preview."""
from __future__ import annotations

from fastapi import APIRouter

from .. import db
from ..parsers.document_parser import ParsedSegment
from ..schemas import ChunkPreviewRequest
from ..services import chunker, websearch

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
async def health():
    ws_ok = await websearch.check_health()
    return {
        "status": "ok",
        "service": "university-party-ai",
        "websearch_online": ws_ok,
    }


@router.get("/system/readiness")
async def system_readiness():
    ws_ok = await websearch.check_health()
    with db.db_session() as conn:
        rows = conn.execute(
            "SELECT id, name, type, model_name, dimension, verified_at, is_default FROM models ORDER BY is_default DESC, updated_at DESC"
        ).fetchall()
        kb_count = conn.execute("SELECT COUNT(*) FROM knowledge_bases").fetchone()[0]

    by_type: dict[str, list[dict]] = {"chat": [], "embedding": [], "rerank": [], "vlm": []}
    for r in rows:
        by_type.setdefault(r["type"], []).append(dict(r))

    def _pick_default(items: list[dict]) -> dict | None:
        return items[0] if items else None

    def_chat = _pick_default(by_type["chat"])
    def_emb = _pick_default(by_type["embedding"])
    def_rerank = _pick_default(by_type["rerank"])
    def_vlm = _pick_default(by_type["vlm"])

    return {
        "has_chat_model": bool(def_chat),
        "has_embedding_model": bool(def_emb),
        "has_rerank_model": bool(def_rerank),
        "has_vlm_model": bool(def_vlm),
        "default_chat_model": def_chat,
        "default_embedding_model": def_emb,
        "default_rerank_model": def_rerank,
        "default_vlm_model": def_vlm,
        "rapidocr_ready": True,
        "websearch_online": ws_ok,
        "kb_count": int(kb_count),
        "ready_for_kb": bool(def_emb),
        "ready_for_chat": bool(def_chat),
    }


@router.post("/chunk-preview")
def preview_chunking(payload: ChunkPreviewRequest):
    items = chunker.chunk_segments(
        [ParsedSegment(page_no=1, section_title="", text=payload.text)],
        chunk_size=payload.chunk_size,
        chunk_overlap=payload.chunk_overlap,
        split_markers=payload.split_markers,
        keep_separator=payload.keep_separator,
    )
    return {
        "total": len(items),
        "chunks": [
            {
                "chunk_index": it.chunk_index,
                "section_title": it.section_title,
                "content": it.content,
                "length": len(it.content),
            }
            for it in items
        ],
    }
