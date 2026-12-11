"""Knowledge base CRUD, tags, pinning, and reindexing."""
from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException

from .. import config, db
from ..schemas import KbCreate, KbUpdate, TagCreate
from ..services import ingest_worker

router = APIRouter(prefix="/api/kbs", tags=["knowledge_bases"])


def _serialize_kb(conn, row) -> dict:
    d = dict(row)
    kb_id = d["id"]
    doc_cnt = conn.execute("SELECT COUNT(*) FROM documents WHERE kb_id = ?", (kb_id,)).fetchone()[0]
    chunk_cnt = conn.execute(
        "SELECT COUNT(*) FROM chunks WHERE kb_id = ? AND chunk_type != 'generated_question'",
        (kb_id,),
    ).fetchone()[0]
    tags = [dict(t) for t in conn.execute("SELECT * FROM knowledge_tags WHERE kb_id = ? ORDER BY created_at", (kb_id,)).fetchall()]
    return {
        "id": d["id"],
        "name": d["name"],
        "description": d["description"],
        "kb_type": d["kb_type"],
        "embedding_model_id": d["embedding_model_id"],
        "chat_model_id": d["chat_model_id"],
        "vlm_model_id": d["vlm_model_id"],
        "chunking_config": db.json_loads_safe(d["chunking_config_json"], config.DEFAULT_CHUNKING),
        "indexing_config": db.json_loads_safe(d["indexing_config_json"], config.DEFAULT_INDEXING),
        "ocr_config": db.json_loads_safe(d["ocr_config_json"], config.DEFAULT_OCR),
        "question_gen_config": db.json_loads_safe(d["question_gen_config_json"], config.DEFAULT_QUESTION_GEN),
        "is_pinned": bool(d["is_pinned"]),
        "pinned_at": d["pinned_at"],
        "document_count": int(doc_cnt),
        "chunk_count": int(chunk_cnt),
        "tags": tags,
        "created_at": d["created_at"],
        "updated_at": d["updated_at"],
    }


@router.get("")
def list_kbs():
    with db.db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM knowledge_bases ORDER BY is_pinned DESC, COALESCE(pinned_at, updated_at) DESC, updated_at DESC"
        ).fetchall()
        return [_serialize_kb(conn, r) for r in rows]


@router.post("")
def create_kb(payload: KbCreate):
    kb_id = str(uuid.uuid4())
    now = db.utc_now()
    with db.db_session() as conn:
        conn.execute(
            """
            INSERT INTO knowledge_bases (
                id, name, description, kb_type, embedding_model_id, chat_model_id, vlm_model_id,
                chunking_config_json, indexing_config_json, ocr_config_json, question_gen_config_json,
                is_pinned, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (
                kb_id,
                payload.name.strip(),
                payload.description.strip(),
                payload.kb_type,
                payload.embedding_model_id,
                payload.chat_model_id,
                payload.vlm_model_id,
                json.dumps(payload.chunking_config.model_dump(), ensure_ascii=False),
                json.dumps(payload.indexing_config.model_dump(), ensure_ascii=False),
                json.dumps(payload.ocr_config.model_dump(), ensure_ascii=False),
                json.dumps(payload.question_gen_config.model_dump(), ensure_ascii=False),
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone()
        return _serialize_kb(conn, row)


@router.get("/{kb_id}")
def get_kb(kb_id: str):
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="知识库不存在。")
        return _serialize_kb(conn, row)


@router.patch("/{kb_id}")
def update_kb(kb_id: str, payload: KbUpdate):
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="知识库不存在。")
        cur = dict(row)
        conn.execute(
            """
            UPDATE knowledge_bases
            SET name = ?, description = ?, embedding_model_id = ?, chat_model_id = ?, vlm_model_id = ?,
                chunking_config_json = ?, indexing_config_json = ?, ocr_config_json = ?, question_gen_config_json = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                payload.name.strip() if payload.name is not None else cur["name"],
                payload.description.strip() if payload.description is not None else cur["description"],
                payload.embedding_model_id if payload.embedding_model_id is not None else cur["embedding_model_id"],
                payload.chat_model_id if payload.chat_model_id is not None else cur["chat_model_id"],
                payload.vlm_model_id if payload.vlm_model_id is not None else cur["vlm_model_id"],
                json.dumps(payload.chunking_config.model_dump(), ensure_ascii=False)
                if payload.chunking_config is not None
                else cur["chunking_config_json"],
                json.dumps(payload.indexing_config.model_dump(), ensure_ascii=False)
                if payload.indexing_config is not None
                else cur["indexing_config_json"],
                json.dumps(payload.ocr_config.model_dump(), ensure_ascii=False)
                if payload.ocr_config is not None
                else cur["ocr_config_json"],
                json.dumps(payload.question_gen_config.model_dump(), ensure_ascii=False)
                if payload.question_gen_config is not None
                else cur["question_gen_config_json"],
                db.utc_now(),
                kb_id,
            ),
        )
        updated = conn.execute("SELECT * FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone()
        return _serialize_kb(conn, updated)


@router.post("/{kb_id}/pin")
def toggle_pin_kb(kb_id: str):
    with db.db_session() as conn:
        row = conn.execute("SELECT is_pinned FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="知识库不存在。")
        new_pin = 0 if row["is_pinned"] else 1
        pinned_at = db.utc_now() if new_pin else None
        conn.execute(
            "UPDATE knowledge_bases SET is_pinned = ?, pinned_at = ?, updated_at = ? WHERE id = ?",
            (new_pin, pinned_at, db.utc_now(), kb_id),
        )
        updated = conn.execute("SELECT * FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone()
        return _serialize_kb(conn, updated)


@router.delete("/{kb_id}")
def delete_kb(kb_id: str):
    with db.db_session() as conn:
        row = conn.execute("SELECT id FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="知识库不存在。")
        db.delete_kb_fts(conn, kb_id)
        conn.execute("DELETE FROM knowledge_bases WHERE id = ?", (kb_id,))
    kb_upload_dir = config.UPLOAD_DIR / kb_id
    if kb_upload_dir.exists():
        shutil.rmtree(kb_upload_dir, ignore_errors=True)
    return {"success": True}


@router.post("/{kb_id}/reindex")
def reindex_kb(kb_id: str):
    with db.db_session() as conn:
        row = conn.execute("SELECT id FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="知识库不存在。")
    count = ingest_worker.enqueue_kb_reindex(kb_id)
    return {"success": True, "queued_documents": count}


@router.get("/{kb_id}/tags")
def list_tags(kb_id: str):
    with db.db_session() as conn:
        rows = conn.execute("SELECT * FROM knowledge_tags WHERE kb_id = ? ORDER BY created_at", (kb_id,)).fetchall()
        return [dict(r) for r in rows]


@router.post("/{kb_id}/tags")
def create_tag(kb_id: str, payload: TagCreate):
    tid = str(uuid.uuid4())
    now = db.utc_now()
    with db.db_session() as conn:
        if not conn.execute("SELECT id FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone():
            raise HTTPException(status_code=404, detail="知识库不存在。")
        exists = conn.execute("SELECT id FROM knowledge_tags WHERE kb_id = ? AND name = ?", (kb_id, payload.name.strip())).fetchone()
        if exists:
            raise HTTPException(status_code=400, detail="同名标签已存在。")
        conn.execute(
            "INSERT INTO knowledge_tags (id, kb_id, name, color, created_at) VALUES (?, ?, ?, ?, ?)",
            (tid, kb_id, payload.name.strip(), payload.color.strip(), now),
        )
        row = conn.execute("SELECT * FROM knowledge_tags WHERE id = ?", (tid,)).fetchone()
        return dict(row)


@router.delete("/tags/{tag_id}")
def delete_tag(tag_id: str):
    with db.db_session() as conn:
        conn.execute("UPDATE documents SET tag_id = '' WHERE tag_id = ?", (tag_id,))
        conn.execute("DELETE FROM knowledge_tags WHERE id = ?", (tag_id,))
    return {"success": True}
