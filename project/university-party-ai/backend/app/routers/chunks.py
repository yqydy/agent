"""Chunk inspection, editing with revision history, creation, and deletion."""
from __future__ import annotations

import uuid
from fastapi import APIRouter, HTTPException

from .. import db
from ..schemas import ChunkCreate, ChunkUpdate
from ..services import ingest_worker

router = APIRouter(tags=["chunks"])


@router.get("/api/documents/{doc_id}/chunks")
def list_chunks(doc_id: str, q: str = "", page: int = 1, page_size: int = 50):
    offset = max(0, (page - 1) * page_size)
    with db.db_session() as conn:
        doc = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if not doc:
            raise HTTPException(status_code=404, detail="文档不存在。")
        sql = "SELECT * FROM chunks WHERE doc_id = ? AND chunk_type = 'text'"
        cnt_sql = "SELECT COUNT(*) FROM chunks WHERE doc_id = ? AND chunk_type = 'text'"
        params: list = [doc_id]
        if q.strip():
            sql += " AND content LIKE ?"
            cnt_sql += " AND content LIKE ?"
            params.append(f"%{q.strip()}%")
        total = conn.execute(cnt_sql, params).fetchone()[0]
        rows = conn.execute(sql + " ORDER BY chunk_index ASC LIMIT ? OFFSET ?", [*params, page_size, offset]).fetchall()

        items = []
        for r in rows:
            gen_qs = [
                g["content"]
                for g in conn.execute(
                    "SELECT content FROM chunks WHERE parent_chunk_id = ? AND chunk_type = 'generated_question' ORDER BY chunk_index",
                    (r["id"],),
                ).fetchall()
            ]
            revs = conn.execute(
                "SELECT id, previous_content, new_content, note, created_at FROM chunk_revisions WHERE chunk_id = ? ORDER BY created_at DESC LIMIT 10",
                (r["id"],),
            ).fetchall()
            items.append(
                {
                    "id": r["id"],
                    "kb_id": r["kb_id"],
                    "doc_id": r["doc_id"],
                    "chunk_index": r["chunk_index"],
                    "content": r["content"],
                    "page_no": r["page_no"],
                    "section_title": r["section_title"],
                    "source_type": r["source_type"],
                    "enable_status": r["enable_status"],
                    "generated_questions": gen_qs,
                    "revisions": [dict(rv) for rv in revs],
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                }
            )
    return {"total": int(total), "page": page, "page_size": page_size, "items": items}


@router.post("/api/documents/{doc_id}/chunks")
def create_chunk(doc_id: str, payload: ChunkCreate):
    with db.db_session() as conn:
        doc = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if not doc:
            raise HTTPException(status_code=404, detail="文档不存在。")
        max_idx = conn.execute(
            "SELECT COALESCE(MAX(chunk_index), -1) FROM chunks WHERE doc_id = ? AND chunk_type = 'text'",
            (doc_id,),
        ).fetchone()[0]
        cid = str(uuid.uuid4())
        now = db.utc_now()
        conn.execute(
            """
            INSERT INTO chunks (
                id, kb_id, doc_id, chunk_index, chunk_type, parent_chunk_id,
                content, tokenized_content, answer_content, similar_questions_json,
                page_no, section_title, source_type, enable_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'text', '', ?, '', '', '[]', ?, ?, 'text', 'enabled', ?, ?)
            """,
            (cid, doc["kb_id"], doc_id, int(max_idx) + 1, payload.content.strip(), payload.page_no, payload.section_title.strip(), now, now),
        )
        conn.execute(
            "UPDATE documents SET chunk_count = chunk_count + 1, updated_at = ? WHERE id = ?",
            (now, doc_id),
        )
    ingest_worker.index_single_chunk_sync(doc["kb_id"], doc_id, cid, payload.content.strip())
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM chunks WHERE id = ?", (cid,)).fetchone()
        return {k: row[k] for k in row.keys() if k != "embedding"}


@router.patch("/api/chunks/{chunk_id}")
def update_chunk(chunk_id: str, payload: ChunkUpdate):
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM chunks WHERE id = ?", (chunk_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="分段不存在。")
        cur = dict(row)
        new_content = payload.content.strip() if payload.content is not None else cur["content"]
        new_section = payload.section_title.strip() if payload.section_title is not None else cur["section_title"]
        new_status = payload.enable_status if payload.enable_status is not None else cur["enable_status"]
        now = db.utc_now()

        if new_content != cur["content"]:
            # Never return stale derived text after an edit, including if embedding fails.
            conn.execute("DELETE FROM chunks_fts WHERE chunk_id IN (SELECT id FROM chunks WHERE parent_chunk_id=?)", (chunk_id,))
            conn.execute("DELETE FROM chunks WHERE parent_chunk_id=?", (chunk_id,))
            db.delete_chunk_fts(conn, chunk_id)
            conn.execute("UPDATE chunks SET tokenized_content='',embedding=NULL,embedding_dim=0 WHERE id=?", (chunk_id,))
            conn.execute(
                "INSERT INTO chunk_revisions (id, chunk_id, previous_content, new_content, note, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (str(uuid.uuid4()), chunk_id, cur["content"], new_content, payload.note.strip(), now),
            )
        conn.execute(
            "UPDATE chunks SET content = ?, section_title = ?, enable_status = ?, updated_at = ? WHERE id = ?",
            (new_content, new_section, new_status, now, chunk_id),
        )

    if new_content != cur["content"]:
        ingest_worker.index_single_chunk_sync(cur["kb_id"], cur["doc_id"], chunk_id, new_content)

    with db.db_session() as conn:
        updated = conn.execute("SELECT * FROM chunks WHERE id = ?", (chunk_id,)).fetchone()
        revs = conn.execute(
            "SELECT id, previous_content, new_content, note, created_at FROM chunk_revisions WHERE chunk_id = ? ORDER BY created_at DESC LIMIT 10",
            (chunk_id,),
        ).fetchall()
        out = {k: updated[k] for k in updated.keys() if k != "embedding"}
        out["revisions"] = [dict(rv) for rv in revs]
        return out


@router.delete("/api/chunks/{chunk_id}")
def delete_chunk(chunk_id: str):
    with db.db_session() as conn:
        row = conn.execute("SELECT doc_id FROM chunks WHERE id = ?", (chunk_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="分段不存在。")
        doc_id = row["doc_id"]
        # Remove child generated questions too
        children = conn.execute("SELECT id FROM chunks WHERE parent_chunk_id = ?", (chunk_id,)).fetchall()
        for ch in children:
            db.delete_chunk_fts(conn, ch["id"])
        conn.execute("DELETE FROM chunks WHERE parent_chunk_id = ?", (chunk_id,))
        db.delete_chunk_fts(conn, chunk_id)
        conn.execute("DELETE FROM chunks WHERE id = ?", (chunk_id,))
        cnt = conn.execute("SELECT COUNT(*) FROM chunks WHERE doc_id = ? AND chunk_type = 'text'", (doc_id,)).fetchone()[0]
        conn.execute("UPDATE documents SET chunk_count = ?, updated_at = ? WHERE id = ?", (cnt, db.utc_now(), doc_id))
    return {"success": True}
