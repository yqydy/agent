"""Retrieval testing endpoint sharing the core hybrid retrieval pipeline."""
from __future__ import annotations

import time
from fastapi import APIRouter

from ..schemas import RetrieveTestRequest
from ..services import retriever

router = APIRouter(prefix="/api", tags=["retrieve"])


@router.post("/retrieve-test")
async def retrieve_test(payload: RetrieveTestRequest):
    t0 = time.perf_counter()
    hits = await retriever.retrieve(
        query=payload.query,
        kb_ids=payload.kb_ids,
        mode=payload.mode,
        embedding_top_k=payload.embedding_top_k,
        vector_threshold=payload.vector_threshold,
        keyword_threshold=payload.keyword_threshold,
        enable_rerank=payload.enable_rerank,
        rerank_model_id=payload.rerank_model_id,
        rerank_top_k=payload.rerank_top_k,
        rerank_threshold=payload.rerank_threshold,
        enable_mmr=payload.enable_mmr,
        include_wiki=payload.include_wiki,
        include_graph=payload.include_graph,
        folder_path=payload.folder_path,
        tag_ids=payload.tag_ids,
        doc_ids=payload.doc_ids,
        expand_neighbors=False,
    )
    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return {
        "query": payload.query,
        "mode": payload.mode,
        "elapsed_ms": elapsed_ms,
        "total": len(hits),
        "hits": [
            {
                "chunk_id": h.chunk_id,
                "kb_id": h.kb_id,
                "kb_name": h.kb_name,
                "doc_id": h.doc_id,
                "doc_title": h.doc_title,
                "filename": h.filename,
                "chunk_index": h.chunk_index,
                "chunk_type": h.chunk_type,
                "content": h.content,
                "answer_content": h.answer_content,
                "matched_question": h.matched_question,
                "page_no": h.page_no,
                "section_title": h.section_title,
                "source_type": h.source_type,
                "vector_score": h.vector_score,
                "keyword_score": h.keyword_score,
                "rrf_score": h.rrf_score,
                "rerank_score": h.rerank_score,
                "final_score": h.final_score,
                "match_sources": h.match_sources,
            }
            for h in hits
        ],
    }
