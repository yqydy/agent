"""Binding rules shared by ingestion, model administration and retrieval."""
from __future__ import annotations

from fastapi import HTTPException

from .. import db


def resolve(conn, model_id: str) -> dict | None:
    if model_id:
        row = conn.execute("SELECT * FROM models WHERE id=? AND type='embedding'", (model_id,)).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM models WHERE type='embedding' ORDER BY is_default DESC,updated_at DESC LIMIT 1"
        ).fetchone()
    return dict(row) if row else None


def identity(model: dict) -> tuple:
    return (model["base_url"].rstrip("/"), model["model_name"], model["dimension"])


def dimensions(conn, kb_id: str) -> set[int]:
    return {r[0] for r in conn.execute("""
        SELECT embedding_dim FROM chunks WHERE kb_id=? AND embedding_dim>0
        UNION SELECT embedding_dim FROM wiki_pages WHERE kb_id=? AND embedding_dim>0
    """, (kb_id, kb_id))}


def check_model_change(conn, model_id: str) -> None:
    if conn.execute("SELECT 1 FROM knowledge_bases WHERE embedding_model_id=? LIMIT 1", (model_id,)).fetchone():
        raise HTTPException(409, "该向量模型已绑定知识库，请新建模型或先解除绑定。")


def bind_for_write(conn, kb_id: str, model: dict, dim: int, *, rebuilding=False) -> None:
    """Pin a default on first write; reject stale workers and mismatched responses."""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    kb = conn.execute("SELECT embedding_model_id FROM knowledge_bases WHERE id=?", (kb_id,)).fetchone()
    current = resolve(conn, kb["embedding_model_id"]) if kb else None
    if not current or current["id"] != model["id"] or identity(current) != identity(model):
        raise ValueError("向量模型配置已变更，请重试。")
    if model["dimension"] and model["dimension"] != dim:
        raise ValueError("模型返回的向量维度与配置不一致，已中止写入。")
    if not rebuilding and dimensions(conn, kb_id) - {dim}:
        raise ValueError("已有向量维度不一致，请先重建索引。")
    conn.execute("UPDATE knowledge_bases SET embedding_model_id=?, embedding_dimension=? WHERE id=?",
                 (model["id"], dim, kb_id))
    db.ensure_vector_index(conn, dim)
