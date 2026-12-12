"""Hybrid Retriever: Vector + FTS5 BM25 + Wiki RAG + GraphRAG + RRF + Rerank + MMR."""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .. import db
from . import document_scope, embedding, graph_service, model_client, relevance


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
    evidence_score: float = 0.0
    school: str = ""
    cohort: str = ""
    scope_label: str = ""
    matched_passage: str = ""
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


def _apply_mmr(items: list[RetrievedChunk], limit: int, lambda_param: float = 0.7) -> list[RetrievedChunk]:
    """Maximal Marginal Relevance deduplication using vectors or token Jaccard."""
    if len(items) <= 1:
        return items[:limit]
    selected: list[RetrievedChunk] = []
    remaining = list(items)
    token_cache: dict[str, set[str]] = {}

    def tokens(item):
        if item.chunk_id not in token_cache:
            token_cache[item.chunk_id] = set(db.tokenize_for_fts(item.content).split())
        return token_cache[item.chunk_id]

    def similarity(a: RetrievedChunk, b: RetrievedChunk) -> float:
        if a.kb_id == b.kb_id and a._vec is not None and b._vec is not None and a._vec.shape == b._vec.shape:
            return float(np.dot(a._vec, b._vec))
        ta, tb = tokens(a), tokens(b)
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


def _scope(kb_ids, tags, docs, folder, scope):
    """Apply identical visibility rules before each route's candidate limit."""
    where = [
        "c.kb_id IN (SELECT value FROM json_each(?))",
        "d.enable_status='enabled'", "c.enable_status='enabled'",
        """(c.chunk_type NOT IN ('generated_question','child') OR EXISTS
            (SELECT 1 FROM chunks parent WHERE parent.id=c.parent_chunk_id
             AND parent.doc_id=c.doc_id AND parent.enable_status='enabled'))""",
    ]
    args = [json.dumps(kb_ids)]
    if tags:
        where.append("""((c.chunk_type='faq' AND c.section_title IN (SELECT value FROM json_each(?)))
            OR (c.chunk_type!='faq' AND (d.tag_id IN (SELECT value FROM json_each(?))
            OR EXISTS (SELECT 1 FROM json_each(d.tag_ids_json) WHERE value IN (SELECT value FROM json_each(?))))))""")
        args.extend([json.dumps(tags)] * 3)
    if docs:
        where.append("c.doc_id IN (SELECT value FROM json_each(?))")
        args.append(json.dumps(docs))
    if folder:
        where.append("(d.folder_path=? OR instr(d.folder_path, ?)=1)")
        args.extend((folder, folder + "/"))
    constraint, extra = scope.sql()
    where.append(constraint)
    return " AND ".join(where), args + extra


def _recall(query, routes, vectors, tags, docs, folder, top_k, enable_mmr, scope, expanded):
    """Score inside SQLite. Fetch text only for the bounded union of visible candidates."""
    raw_vec, raw_fts, graph = [], [], {}
    kb_ids = list(routes)
    wiki = [kid for kid, r in routes.items() if r["wiki"] and not (tags or docs or folder or scope.explicit)]
    graph_ids = [kid for kid, r in routes.items() if r["graph"]]
    limit = min(1000, max(32, top_k * 10))
    wiki_filter = "status='published' AND kb_id IN (SELECT value FROM json_each(?)) AND length(trim(content))>0"
    with db.read_session() as conn:
        conn.execute("BEGIN")
        for key, qvec in vectors.items():
            group = [kid for kid, r in routes.items() if r["model"] == key]
            where, args = _scope(group, tags, docs, folder, scope)
            dim = int(qvec.size)
            table = f"kb_vec_{dim}"
            eligible = f"""SELECT c.id FROM chunks c JOIN documents d ON d.id=c.doc_id
                           WHERE {where} AND c.embedding_dim=?"""
            args.append(dim)
            pages = [kid for kid in group if kid in wiki]
            if pages:
                eligible += f" UNION ALL SELECT 'wiki:'||id FROM wiki_pages WHERE {wiki_filter} AND embedding_dim=?"
                args.extend([json.dumps(pages), dim])
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone():
                raise ValueError("未找到对应维度的向量索引，请重建知识库索引。")
            rows = conn.execute(f"""SELECT id, distance FROM {table}
                WHERE embedding MATCH ? AND k=? AND id IN ({eligible}) ORDER BY distance""",
                [np.asarray(qvec, dtype=np.float32).tobytes(), limit, *args]).fetchall()
            raw_vec.extend((row["id"], 1.0 - row["distance"]) for row in rows if row["distance"] is not None)

        keyword = [kid for kid, r in routes.items() if r["keyword"]]
        # Wiki-only libraries have no document RAG routes but still index published pages.
        pages = [kid for kid in wiki if routes[kid]["wiki_keyword"]]
        expression = db.sanitize_fts5_query(query) if keyword or pages else ""
        if expression and expanded:
            expression += " OR " + " OR ".join(f'"{word}"' for word in expanded)
        if expression:
            where, args = _scope(keyword, tags, docs, folder, scope)
            raw_fts = conn.execute(f"""
                SELECT f.chunk_id, bm25(chunks_fts) AS bm FROM chunks_fts f
                CROSS JOIN chunks c ON c.id=f.chunk_id CROSS JOIN documents d ON d.id=c.doc_id
                WHERE chunks_fts MATCH ? AND {where} ORDER BY bm LIMIT ?
            """, [expression, *args, limit]).fetchall()
            if pages:
                raw_fts.extend(conn.execute(f"""
                    SELECT 'wiki:'||w.id,bm25(wiki_pages_fts) AS bm FROM wiki_pages_fts f
                    CROSS JOIN wiki_pages w ON w.id=f.page_id
                    WHERE wiki_pages_fts MATCH ? AND w.status='published' AND length(trim(w.content))>0
                      AND w.kb_id IN (SELECT value FROM json_each(?)) ORDER BY bm LIMIT ?
                """, [expression, json.dumps(pages), top_k]).fetchall())

        if graph_ids:
            graph = dict(graph_service.search_graph_chunk_ids(graph_ids, query, limit=None))
        ids = set(graph) | {r[0] for r in raw_vec} | {r[0] for r in raw_fts}
        if not ids:
            return {}, [], [], {}
        where, args = _scope(kb_ids, tags, docs, folder, scope)
        chunk_ids = json.dumps([x for x in ids if not x.startswith("wiki:")])
        vec_column = "c.embedding" if enable_mmr else "NULL"
        rows = conn.execute(f"""
            WITH matched(id) AS (SELECT value FROM json_each(?)),
            wanted(id) AS (SELECT id FROM matched UNION
                SELECT parent_chunk_id FROM chunks WHERE id IN matched AND chunk_type IN ('generated_question','child'))
            SELECT c.id,c.kb_id,c.doc_id,d.title AS doc_title,d.filename,d.school,d.cohort,d.edition,d.historical,c.chunk_index,c.chunk_type,
                   c.parent_chunk_id,c.content,c.tokenized_content,c.answer_content,c.page_no,
                   c.section_title,c.source_type,{vec_column} AS embedding
            FROM chunks c JOIN documents d ON d.id=c.doc_id
            WHERE c.id IN wanted AND {where}
        """, [chunk_ids, *args]).fetchall()
        by_id = {r["id"]: dict(r) for r in rows}
        page_ids = [x[5:] for x in ids if x.startswith("wiki:")]
        if wiki and page_ids:
            for w in conn.execute(f"""SELECT id,kb_id,title,slug,substr(content,1,4000) AS content,
                    tokenized_content,{'embedding' if enable_mmr else 'NULL'} AS embedding
                    FROM wiki_pages WHERE id IN (SELECT value FROM json_each(?)) AND {wiki_filter}""",
                    (json.dumps(page_ids), json.dumps(wiki))):
                wid = "wiki:" + w["id"]
                by_id[wid] = dict(id=wid, kb_id=w["kb_id"], doc_id=w["id"], doc_title="Wiki · " + w["title"],
                    filename=w["slug"], chunk_index=0, chunk_type="wiki", content=w["content"],
                    tokenized_content=w["tokenized_content"], answer_content="", page_no=0,
                    section_title="Wiki 维基页面", source_type="wiki", embedding=w["embedding"])
        for row in by_id.values():
            row["kb_name"] = routes[row["kb_id"]]["name"]
        graph = {cid: hint for cid, hint in graph.items() if cid in by_id and by_id[cid]["kb_id"] in graph_ids}
        return by_id, raw_vec, raw_fts, dict(list(graph.items())[:10])


def _plan(kb_ids, mode, include_wiki, include_graph, enable_rerank, rerank_model_id, query):
    routes, models = {}, {}
    with db.read_session() as conn:
        rows = conn.execute("""SELECT id,name,embedding_model_id,indexing_config_json
                            FROM knowledge_bases WHERE id IN (SELECT value FROM json_each(?))""",
                            (json.dumps(kb_ids),)).fetchall()
        for row in rows:
            kid = row["id"]
            cfg = db.json_loads_safe(row["indexing_config_json"], {})
            key = None
            if mode != "keyword" and cfg.get("vector_enabled", True):
                model = embedding.resolve(conn, row["embedding_model_id"])
                if model:
                    dims = embedding.dimensions(conn, kid)
                    if len(dims) > 1 or (model["dimension"] and dims - {model["dimension"]}):
                        raise ValueError("知识库向量维度不一致，请先重建索引。")
                    if dims:
                        key = (*embedding.identity(model)[:2], next(iter(dims)))
                        models[key] = model
            routes[kid] = dict(name=row["name"], model=key,
                wiki_keyword=mode != "vector" and (cfg.get("keyword_enabled", True) or not cfg.get("vector_enabled", True)),
                keyword=mode != "vector" and cfg.get("keyword_enabled", True),
                wiki=include_wiki and cfg.get("wiki_enabled", True),
                graph=include_graph and cfg.get("graph_enabled", False))
        rerank = _get_model_cfg(conn, rerank_model_id, "rerank") if enable_rerank else None
        if enable_rerank and (not rerank or (rerank_model_id and rerank["id"] != rerank_model_id)):
            raise ValueError("所选精排模型不可用，请配置 Rerank 模型或关闭精排。")
        scope = document_scope.resolve(conn, query, kb_ids)
    return routes, models, rerank, scope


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
    enable_query_expansion: bool = True,
) -> list[RetrievedChunk]:
    """Execute hybrid retrieval: Search (Chunks + Wiki + GraphRAG) -> Merge(RRF) -> Rerank -> MMR."""
    if not query.strip() or not kb_ids:
        return []

    routes, models, rerank_cfg, scope = await asyncio.to_thread(
        _plan, kb_ids, mode, include_wiki, include_graph, enable_rerank, rerank_model_id, query)
    focused = relevance.focus(query, scope)
    expanded = relevance.alternatives(focused) if enable_query_expansion and mode != "vector" else ()
    if not routes:
        return []

    async def embed_query(key, model):
        vecs = await model_client.embed_texts(model, [focused if scope.explicit else query])
        if vecs.shape != (1, key[-1]) or not np.isfinite(vecs).all():
            raise ValueError("查询向量与知识库维度不一致或包含无效值。")
        return key, vecs[0]

    vectors = dict(await asyncio.gather(*(embed_query(k, m) for k, m in models.items())))
    by_id, vector_rows, keyword_rows, graph_hits = await asyncio.to_thread(
        _recall, focused, routes, vectors, tag_ids or [], doc_ids or [], folder_path.strip().rstrip("/"),
        embedding_top_k, enable_mmr, scope, expanded)
    if not by_id:
        return []

    matched_passages = {}

    def canonical(cid):
        row = by_id[cid]
        if row["chunk_type"] == "child":
            matched_passages.setdefault(row["parent_chunk_id"], row["content"])
            return row["parent_chunk_id"], ""
        if row["chunk_type"] == "generated_question":
            return row["parent_chunk_id"], row["content"]
        return cid, ""

    pool_size = max(16, embedding_top_k * 3)
    vector_ranks, keyword_ranks = {}, {}
    for cid, score in sorted(vector_rows, key=lambda item: -item[1]):
        if score < vector_threshold or cid not in by_id:
            continue
        target, question = canonical(cid)
        if target in by_id and target not in vector_ranks:
            vector_ranks[target] = (score, len(vector_ranks) + 1, question)
            if len(vector_ranks) >= pool_size:
                break

    query_tokens = set(db.tokenize_for_fts(focused).split()) if keyword_rows else set()
    expansion_tokens = set(expanded)
    for cid, bm in sorted(keyword_rows, key=lambda item: item[1]):
        if cid not in by_id:
            continue
        raw = max(0.0, -bm)
        doc_tokens = set(by_id[cid]["tokenized_content"].split())
        coverage = len(query_tokens & doc_tokens) / max(1, len(query_tokens))
        score = max(raw / (raw + 1.5), 0.85 * coverage)
        if expansion_tokens & doc_tokens:
            score = max(score, 0.35 + 0.4 * coverage)
        if score < keyword_threshold:
            continue
        target, question = canonical(cid)
        if target in by_id and target not in keyword_ranks:
            keyword_ranks[target] = (score, len(keyword_ranks) + 1, question)
            if len(keyword_ranks) >= pool_size:
                break

    # 4. Merge + RRF Fusion
    all_ids = set(vector_ranks.keys()) | set(keyword_ranks.keys()) | set(graph_hits.keys())
    if not all_ids:
        return []

    rrf_k = 60.0
    max_possible_rrf = (1.0 / (rrf_k + 1.0)) * (2.0 if mode == "hybrid" else 1.0)
    merged: list[RetrievedChunk] = []

    scorer = relevance.Scorer(query, focused, expanded)
    for cid in sorted(all_ids):
        canon = by_id[cid]
        v_score, v_rank, v_mq = vector_ranks.get(cid, (0.0, 0, ""))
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
        evidence = scorer.score(canon["content"] + " " + canon["answer_content"])
        if mode == "hybrid":
            # RRF rewards agreement, but close neighboring ranks need evidence to break ties.
            base_score = 0.40 * rrf_norm + 0.25 * v_score + 0.35 * evidence
        elif mode == "keyword":
            base_score = 0.5 * k_score + 0.5 * evidence
        if cid in matched_passages:
            sources.append("child")
        if any(term in canon["content"] for term in expanded):
            sources.append("expansion")
        if g_hint:
            base_score = min(1.0, max(base_score + 0.18, 0.45))

        cvec = None
        if canon.get("embedding") and routes[canon["kb_id"]]["model"] is not None:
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
                evidence_score=round(evidence, 4),
                matched_passage=matched_passages.get(cid, ""),
                school=canon.get("school", ""), cohort=canon.get("cohort", ""),
                scope_label=" · ".join(x for x in (
                    canon.get("school"), (canon.get("cohort") or "") + "届" if canon.get("cohort") else "",
                    (canon.get("edition") or "") + "年版" if canon.get("edition") else "",
                    "历史资料" if canon.get("historical") else "") if x),
                _vec=cvec,
            )
        )

    merged.sort(key=lambda x: (x.final_score, x.vector_score, x.keyword_score), reverse=True)
    candidates = merged[: max(embedding_top_k, rerank_top_k * 2)]

    # 5. Rerank + Composite Score
    if enable_rerank and rerank_cfg and candidates:
        docs_for_rerank = [
            "\n".join(x for x in (c.scope_label, c.doc_title, c.section_title, c.content, c.answer_content) if x)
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
        candidates = await asyncio.to_thread(_apply_mmr, candidates, target_limit)
    else:
        candidates = candidates[:target_limit]

    # 6. Optional neighbor context expansion for text chunks
    if expand_neighbors and candidates:
        with db.read_session() as conn:
            for item in candidates:
                if item.chunk_type in ("faq", "wiki"):
                    continue
                neighbors = conn.execute(
                    """
                    SELECT chunk_index, content FROM chunks
                    WHERE doc_id = ? AND chunk_type = 'text' AND enable_status='enabled' AND chunk_index IN (?, ?)
                    ORDER BY chunk_index
                    """,
                    (item.doc_id, item.chunk_index - 1, item.chunk_index + 1),
                ).fetchall()
                if neighbors:
                    item.neighbor_context = "\n".join(n["content"] for n in neighbors)

    return candidates
