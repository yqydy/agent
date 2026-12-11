"""Hybrid Retriever: Vector + FTS5 BM25 + Wiki RAG + GraphRAG + RRF + Rerank + MMR."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .. import db
from . import graph_service, model_client


@dataclass
class RetrievedChunk:
    chunk_id: str
    kb_id: str
    kb_name: str
    doc_id: str
    doc_title: str
    filename: str
    chunk_index: int
    chunk_type: str  # "text" | "faq" | "generated_question" | "wiki"
    content: str
    answer_content: str = ""
    matched_question: str = ""
    page_no: int = 0
    section_title: str = ""
    source_type: str = "text"
    vector_score: float = 0.0
    keyword_score: float = 0.0
    rrf_score: float = 0.0
    rerank_score: float = 0.0
    final_score: float = 0.0
    match_sources: list[str] = field(default_factory=list)
    neighbor_context: str = ""
    _vec: np.ndarray | None = None


def _get_model_cfg(conn, model_id: str, model_type: str) -> dict[str, Any] | None:
    if model_id:
        row = conn.execute("SELECT * FROM models WHERE id = ? AND type = ?", (model_id, model_type)).fetchone()
        if row:
            return dict(row)
    row = conn.execute(
        "SELECT * FROM models WHERE type = ? ORDER BY is_default DESC, updated_at DESC LIMIT 1",
        (model_type,),
    ).fetchone()
    return dict(row) if row else None


def _resolve_embedding_model_for_kbs(conn, kb_ids: list[str]) -> dict[str, Any] | None:
    if kb_ids:
        placeholders = ",".join("?" for _ in kb_ids)
        rows = conn.execute(
            f"SELECT embedding_model_id FROM knowledge_bases WHERE id IN ({placeholders})",
            kb_ids,
        ).fetchall()
        for r in rows:
            if r["embedding_model_id"]:
                cfg = _get_model_cfg(conn, r["embedding_model_id"], "embedding")
                if cfg:
                    return cfg
    return _get_model_cfg(conn, "", "embedding")


def _apply_mmr(items: list[RetrievedChunk], limit: int, lambda_param: float = 0.7) -> list[RetrievedChunk]:
    """Maximal Marginal Relevance deduplication using vectors or token Jaccard."""
    if len(items) <= 1:
        return items[:limit]
    selected: list[RetrievedChunk] = []
    remaining = list(items)

    def similarity(a: RetrievedChunk, b: RetrievedChunk) -> float:
        if a._vec is not None and b._vec is not None and a._vec.shape == b._vec.shape:
            return float(np.dot(a._vec, b._vec))
        ta = set(db.tokenize_for_fts(a.content).split())
        tb = set(db.tokenize_for_fts(b.content).split())
        if not ta or not tb:
            return 0.0
        return len(ta & tb) / len(ta | tb)

    while remaining and len(selected) < limit:
        if not selected:
            selected.append(remaining.pop(0))
            continue
        best_idx = 0
        best_mmr = -1e9
        for idx, cand in enumerate(remaining):
            max_sim = max(similarity(cand, sel) for sel in selected)
            mmr_score = lambda_param * cand.final_score - (1.0 - lambda_param) * max_sim
            if mmr_score > best_mmr:
                best_mmr = mmr_score
                best_idx = idx
        selected.append(remaining.pop(best_idx))
    return selected


def _build_filter_sql(
    kb_ids: list[str],
    tag_ids: list[str],
    doc_ids: list[str],
    folder_path: str = "",
) -> tuple[str, list[Any]]:
    kb_ph = ",".join("?" for _ in kb_ids)
    clauses = [
        f"c.kb_id IN ({kb_ph})",
        "d.enable_status = 'enabled'",
        "c.enable_status = 'enabled'",
    ]
    params: list[Any] = list(kb_ids)
    if tag_ids:
        t_ph = ",".join("?" for _ in tag_ids)
        clauses.append(f"d.tag_id IN ({t_ph})")
        params.extend(tag_ids)
    if doc_ids:
        d_ph = ",".join("?" for _ in doc_ids)
        clauses.append(f"c.doc_id IN ({d_ph})")
        params.extend(doc_ids)
    clean_folder = (folder_path or "").strip().rstrip("/")
    if clean_folder and clean_folder != "/":
        clauses.append("(d.folder_path = ? OR d.folder_path LIKE ?)")
        params.extend([clean_folder, f"{clean_folder}/%"])
    return " AND ".join(clauses), params


async def retrieve(
    query: str,
    kb_ids: list[str],
    mode: str = "hybrid",  # "hybrid" | "vector" | "keyword"
    embedding_top_k: int = 20,
    vector_threshold: float = 0.2,
    keyword_threshold: float = 0.3,
    enable_rerank: bool = False,
    rerank_model_id: str = "",
    rerank_top_k: int = 10,
    rerank_threshold: float = 0.3,
    enable_mmr: bool = True,
    include_wiki: bool = True,
    include_graph: bool = True,
    folder_path: str = "",
    tag_ids: list[str] | None = None,
    doc_ids: list[str] | None = None,
    expand_neighbors: bool = False,
) -> list[RetrievedChunk]:
    """Execute hybrid retrieval: Search (Chunks + Wiki + GraphRAG) -> Merge(RRF) -> Rerank -> MMR."""
    if not query.strip() or not kb_ids:
        return []

    tag_ids = tag_ids or []
    doc_ids = doc_ids or []
    where_sql, base_params = _build_filter_sql(kb_ids, tag_ids, doc_ids, folder_path=folder_path)

    with db.db_session() as conn:
        emb_cfg = _resolve_embedding_model_for_kbs(conn, kb_ids)
        rerank_cfg = _get_model_cfg(conn, rerank_model_id, "rerank") if enable_rerank else None
        kb_ph = ",".join("?" for _ in kb_ids)
        kb_rows = conn.execute(
            f"SELECT id, name, indexing_config_json FROM knowledge_bases WHERE id IN ({kb_ph})",
            kb_ids,
        ).fetchall()
        kb_names = {r["id"]: r["name"] for r in kb_rows}
        wiki_kb_ids = [
            r["id"]
            for r in kb_rows
            if include_wiki and bool(db.json_loads_safe(r["indexing_config_json"], {}).get("wiki_enabled", True))
        ]

        rows = conn.execute(
            f"""
            SELECT c.id, c.kb_id, kb.name AS kb_name, c.doc_id, d.title AS doc_title,
                   d.filename, c.chunk_index, c.chunk_type, c.parent_chunk_id,
                   c.content, c.tokenized_content, c.answer_content, c.page_no, c.section_title,
                   c.source_type, c.embedding, c.embedding_dim
            FROM chunks c
            JOIN documents d ON d.id = c.doc_id
            JOIN knowledge_bases kb ON kb.id = c.kb_id
            WHERE {where_sql}
            """,
            base_params,
        ).fetchall()

        wiki_rows = []
        if wiki_kb_ids and not doc_ids and not tag_ids:
            w_ph = ",".join("?" for _ in wiki_kb_ids)
            wiki_rows = conn.execute(
                f"""
                SELECT id, kb_id, slug, title, content, tokenized_content, embedding, embedding_dim
                FROM wiki_pages
                WHERE kb_id IN ({w_ph}) AND status = 'published' AND length(trim(content)) > 0
                """,
                wiki_kb_ids,
            ).fetchall()

    if not rows and not wiki_rows:
        return []

    by_id: dict[str, dict[str, Any]] = {}
    for r in rows:
        by_id[r["id"]] = dict(r)
    for w in wiki_rows:
        wd = dict(w)
        wid = f"wiki:{wd['id']}"
        by_id[wid] = {
            "id": wid,
            "raw_wiki_id": wd["id"],
            "kb_id": wd["kb_id"],
            "kb_name": kb_names.get(wd["kb_id"], "知识库"),
            "doc_id": wd["id"],
            "doc_title": f"Wiki · {wd['title']}",
            "filename": wd["slug"],
            "chunk_index": 0,
            "chunk_type": "wiki",
            "parent_chunk_id": "",
            "content": wd["content"][:4000],
            "tokenized_content": wd["tokenized_content"],
            "answer_content": "",
            "page_no": 0,
            "section_title": "Wiki 维基页面",
            "source_type": "wiki",
            "embedding": wd["embedding"],
            "embedding_dim": wd["embedding_dim"],
        }

    def resolve_canonical(raw_row: dict[str, Any]) -> tuple[dict[str, Any], str]:
        if raw_row["chunk_type"] == "generated_question" and raw_row["parent_chunk_id"]:
            parent = by_id.get(raw_row["parent_chunk_id"])
            if parent:
                return parent, raw_row["content"]
        return raw_row, ""

    # 1. Vector route (chunks + wiki pages)
    vector_ranks: dict[str, tuple[float, int, str, np.ndarray | None]] = {}
    if mode in ("hybrid", "vector") and emb_cfg:
        q_vecs = await model_client.embed_texts(emb_cfg, [query])
        if len(q_vecs) > 0:
            q_vec = q_vecs[0]
            q_dim = int(q_vec.shape[0])
            cand_rows = [r for r in by_id.values() if r["embedding"] is not None and r["embedding_dim"] == q_dim]
            if cand_rows:
                mat = np.vstack([np.frombuffer(r["embedding"], dtype=np.float32) for r in cand_rows])
                sims = mat @ q_vec
                order = np.argsort(-sims)
                scored_list: list[tuple[str, float, str, np.ndarray | None]] = []
                for idx in order:
                    score = float(sims[idx])
                    if score < vector_threshold:
                        break
                    r = cand_rows[int(idx)]
                    canon, matched_q = resolve_canonical(r)
                    scored_list.append(
                        (
                            canon["id"],
                            score,
                            matched_q,
                            np.frombuffer(canon["embedding"], dtype=np.float32) if canon["embedding"] else None,
                        )
                    )
                rank = 0
                for cid, score, matched_q, cvec in scored_list:
                    if cid in vector_ranks:
                        continue
                    rank += 1
                    vector_ranks[cid] = (score, rank, matched_q, cvec)
                    if rank >= embedding_top_k:
                        break

    # 2. Keyword FTS5 route (chunks + wiki pages)
    keyword_ranks: dict[str, tuple[float, int, str]] = {}
    if mode in ("hybrid", "keyword"):
        fts_query = db.sanitize_fts5_query(query)
        if fts_query:
            kb_ph = ",".join("?" for _ in kb_ids)
            with db.db_session() as conn:
                fts_rows = conn.execute(
                    f"""
                    SELECT f.chunk_id AS target_id, bm25(chunks_fts) AS raw_bm25
                    FROM chunks_fts f
                    WHERE chunks_fts MATCH ? AND f.kb_id IN ({kb_ph})
                    ORDER BY raw_bm25 ASC
                    LIMIT ?
                    """,
                    [fts_query, *kb_ids, embedding_top_k * 3],
                ).fetchall()
                wiki_fts_rows = []
                if wiki_kb_ids:
                    w_ph = ",".join("?" for _ in wiki_kb_ids)
                    wiki_fts_rows = conn.execute(
                        f"""
                        SELECT ('wiki:' || f.page_id) AS target_id, bm25(wiki_pages_fts) AS raw_bm25
                        FROM wiki_pages_fts f
                        WHERE wiki_pages_fts MATCH ? AND f.kb_id IN ({w_ph})
                        ORDER BY raw_bm25 ASC
                        LIMIT ?
                        """,
                        [fts_query, *wiki_kb_ids, embedding_top_k],
                    ).fetchall()

            combined_fts = list(fts_rows) + list(wiki_fts_rows)
            combined_fts.sort(key=lambda r: float(r["raw_bm25"]))
            query_tokens = set(db.tokenize_for_fts(query).split())
            rank = 0
            for fr in combined_fts:
                raw_row = by_id.get(fr["target_id"])
                if not raw_row:
                    continue
                pos_bm25 = max(0.0, -float(fr["raw_bm25"]))
                bm25_norm = pos_bm25 / (pos_bm25 + 1.5)
                doc_tokens = set((raw_row.get("tokenized_content") or "").split())
                coverage = (len(query_tokens & doc_tokens) / len(query_tokens)) if query_tokens else 0.0
                kw_score = max(bm25_norm, 0.85 * coverage)
                if kw_score < keyword_threshold:
                    continue
                canon, matched_q = resolve_canonical(raw_row)
                cid = canon["id"]
                if cid in keyword_ranks:
                    continue
                rank += 1
                keyword_ranks[cid] = (kw_score, rank, matched_q)
                if rank >= embedding_top_k:
                    break

    # 3. GraphRAG 1-hop entity/relation route
    graph_hits: dict[str, str] = {}
    if include_graph:
        for cid, hint in graph_service.search_graph_chunk_ids(kb_ids, query, limit=10):
            if cid in by_id:
                graph_hits[cid] = hint

    # 4. Merge + RRF Fusion
    all_ids = set(vector_ranks.keys()) | set(keyword_ranks.keys()) | set(graph_hits.keys())
    if not all_ids:
        return []

    rrf_k = 60.0
    max_possible_rrf = (1.0 / (rrf_k + 1.0)) * (2.0 if mode == "hybrid" else 1.0)
    merged: list[RetrievedChunk] = []

    for cid in all_ids:
        canon = by_id[cid]
        v_score, v_rank, v_mq, cvec = vector_ranks.get(cid, (0.0, 0, "", None))
        k_score, k_rank, k_mq = keyword_ranks.get(cid, (0.0, 0, ""))
        g_hint = graph_hits.get(cid, "")

        rrf_raw = (1.0 / (rrf_k + v_rank) if v_rank else 0.0) + (1.0 / (rrf_k + k_rank) if k_rank else 0.0)
        rrf_norm = min(1.0, rrf_raw / max_possible_rrf) if max_possible_rrf > 0 else 0.0
        sources: list[str] = []
        if v_rank:
            sources.append("vector")
        if k_rank:
            sources.append("keyword")
        if g_hint:
            sources.append("graph")
        matched_q = v_mq or k_mq or g_hint
        if v_mq or k_mq:
            sources.append("generated_question")
        if canon["chunk_type"] == "faq":
            sources.append("faq")
        if canon["chunk_type"] == "wiki":
            sources.append("wiki")

        base_score = rrf_norm if mode == "hybrid" else (v_score if mode == "vector" else k_score)
        if g_hint:
            base_score = min(1.0, max(base_score + 0.18, 0.45))

        if cvec is None and canon.get("embedding"):
            cvec = np.frombuffer(canon["embedding"], dtype=np.float32)

        merged.append(
            RetrievedChunk(
                chunk_id=cid,
                kb_id=canon["kb_id"],
                kb_name=canon["kb_name"],
                doc_id=canon["doc_id"],
                doc_title=canon["doc_title"],
                filename=canon["filename"] or canon["doc_title"],
                chunk_index=int(canon["chunk_index"]),
                chunk_type="generated_question" if (v_mq or k_mq) else canon["chunk_type"],
                content=canon["content"],
                answer_content=canon["answer_content"] or "",
                matched_question=matched_q,
                page_no=int(canon["page_no"] or 0),
                section_title=canon["section_title"] or "",
                source_type=canon["source_type"] or "text",
                vector_score=round(v_score, 4),
                keyword_score=round(k_score, 4),
                rrf_score=round(rrf_norm, 4),
                rerank_score=0.0,
                final_score=round(base_score, 4),
                match_sources=sources,
                _vec=cvec,
            )
        )

    merged.sort(key=lambda x: (x.final_score, x.vector_score, x.keyword_score), reverse=True)
    candidates = merged[: max(embedding_top_k, rerank_top_k * 2)]

    # 5. Rerank + Composite Score
    if enable_rerank and rerank_cfg and candidates:
        docs_for_rerank = [
            f"{c.content}\n{c.answer_content}".strip() if c.answer_content else c.content
            for c in candidates
        ]
        reranked = await model_client.rerank_documents(rerank_cfg, query, docs_for_rerank, top_n=len(candidates))
        score_map = {r["index"]: r["score"] for r in reranked}
        filtered: list[RetrievedChunk] = []
        for idx, cand in enumerate(candidates):
            r_score = float(score_map.get(idx, 0.0))
            if r_score < rerank_threshold:
                continue
            cand.rerank_score = round(r_score, 4)
            cand.final_score = round(0.7 * r_score + 0.3 * cand.final_score, 4)
            if "rerank" not in cand.match_sources:
                cand.match_sources.append("rerank")
            filtered.append(cand)
        filtered.sort(key=lambda x: x.final_score, reverse=True)
        candidates = filtered

    target_limit = rerank_top_k if (enable_rerank and rerank_cfg) else embedding_top_k
    if enable_mmr and candidates:
        candidates = _apply_mmr(candidates, limit=target_limit)
    else:
        candidates = candidates[:target_limit]

    # 6. Optional neighbor context expansion for text chunks
    if expand_neighbors and candidates:
        with db.db_session() as conn:
            for item in candidates:
                if item.chunk_type in ("faq", "wiki"):
                    continue
                neighbors = conn.execute(
                    """
                    SELECT chunk_index, content FROM chunks
                    WHERE doc_id = ? AND chunk_type = 'text' AND chunk_index IN (?, ?)
                    ORDER BY chunk_index
                    """,
                    (item.doc_id, item.chunk_index - 1, item.chunk_index + 1),
                ).fetchall()
                if neighbors:
                    item.neighbor_context = "\n".join(n["content"] for n in neighbors)

    return candidates
