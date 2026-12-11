"""Document upload, URL import, manual docs, FAQ management, and downloads."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from openpyxl import load_workbook

from .. import config, db
from ..schemas import DocumentUpdate, FaqItemCreate, FaqItemUpdate, ManualDocRequest, UrlImportRequest
from ..services import ingest_worker

router = APIRouter(tags=["documents"])


def _ensure_kb(conn, kb_id: str) -> dict:
    row = conn.execute("SELECT * FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="知识库不存在。")
    return dict(row)


def _ensure_faq_container_doc(conn, kb_id: str) -> str:
    row = conn.execute(
        "SELECT id FROM documents WHERE kb_id = ? AND source_type = 'faq' ORDER BY created_at LIMIT 1",
        (kb_id,),
    ).fetchone()
    if row:
        return row["id"]
    doc_id = str(uuid.uuid4())
    now = db.utc_now()
    conn.execute(
        """
        INSERT INTO documents (
            id, kb_id, source_type, title, filename, file_ext, file_size, file_hash,
            stored_path, source_url, tag_id, parse_status, progress_stage, enable_status,
            created_at, updated_at
        ) VALUES (?, ?, 'faq', '问答知识条目', '', 'faq', 0, '', '', '', '', 'completed', '就绪', 'enabled', ?, ?)
        """,
        (doc_id, kb_id, now, now),
    )
    return doc_id


@router.get("/api/kbs/{kb_id}/documents")
def list_documents(kb_id: str, tag_id: str = "", q: str = ""):
    with db.db_session() as conn:
        _ensure_kb(conn, kb_id)
        sql = "SELECT * FROM documents WHERE kb_id = ? AND source_type != 'faq'"
        params: list = [kb_id]
        if tag_id:
            sql += " AND tag_id = ?"
            params.append(tag_id)
        if q.strip():
            sql += " AND (title LIKE ? OR filename LIKE ?)"
            like = f"%{q.strip()}%"
            params.extend([like, like])
        sql += " ORDER BY created_at DESC"
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]


@router.post("/api/kbs/{kb_id}/documents/upload")
async def upload_documents(
    kb_id: str,
    files: list[UploadFile] = File(...),
    tag_id: str = Form(default=""),
):
    with db.db_session() as conn:
        _ensure_kb(conn, kb_id)

    created_docs: list[dict] = []
    kb_dir = config.UPLOAD_DIR / kb_id
    kb_dir.mkdir(parents=True, exist_ok=True)

    for file in files:
        orig_name = Path(file.filename or "untitled.txt").name
        ext = Path(orig_name).suffix.lower()
        if ext not in config.SUPPORTED_UPLOAD_EXTENSIONS:
            raise HTTPException(status_code=400, detail=f"不支持的文件格式：{orig_name}")
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail=f"文件内容为空：{orig_name}")
        if len(raw) > 100 * 1024 * 1024:
            raise HTTPException(status_code=400, detail=f"文件超过 100MB 限制：{orig_name}")

        file_hash = hashlib.sha256(raw).hexdigest()
        doc_id = str(uuid.uuid4())
        stored_path = kb_dir / f"{doc_id}{ext}"
        stored_path.write_bytes(raw)
        now = db.utc_now()

        with db.db_session() as conn:
            dup = conn.execute(
                "SELECT id, title FROM documents WHERE kb_id = ? AND file_hash = ?",
                (kb_id, file_hash),
            ).fetchone()
            if dup:
                stored_path.unlink(missing_ok=True)
                raise HTTPException(status_code=400, detail=f"知识库中已存在相同内容文件：《{dup['title']}》")
            conn.execute(
                """
                INSERT INTO documents (
                    id, kb_id, source_type, title, filename, file_ext, file_size, file_hash,
                    stored_path, source_url, tag_id, parse_status, progress_stage, enable_status,
                    created_at, updated_at
                ) VALUES (?, ?, 'file', ?, ?, ?, ?, ?, ?, '', ?, 'queued', '等待解析', 'enabled', ?, ?)
                """,
                (doc_id, kb_id, Path(orig_name).stem, orig_name, ext, len(raw), file_hash, str(stored_path), tag_id, now, now),
            )
            row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
            created_docs.append(dict(row))

        ingest_worker.enqueue_document(doc_id)

    return created_docs


@router.post("/api/kbs/{kb_id}/documents/url")
def import_url_document(kb_id: str, payload: UrlImportRequest):
    with db.db_session() as conn:
        _ensure_kb(conn, kb_id)
        doc_id = str(uuid.uuid4())
        now = db.utc_now()
        title = payload.title.strip() or payload.url.strip()[:120]
        conn.execute(
            """
            INSERT INTO documents (
                id, kb_id, source_type, title, filename, file_ext, file_size, file_hash,
                stored_path, source_url, tag_id, parse_status, progress_stage, enable_status,
                created_at, updated_at
            ) VALUES (?, ?, 'url', ?, '', '.html', 0, '', '', ?, ?, 'queued', '等待抓取网页', 'enabled', ?, ?)
            """,
            (doc_id, kb_id, title, payload.url.strip(), payload.tag_id, now, now),
        )
        row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
    ingest_worker.enqueue_document(doc_id)
    return dict(row)


@router.post("/api/kbs/{kb_id}/documents/manual")
def create_manual_document(kb_id: str, payload: ManualDocRequest):
    with db.db_session() as conn:
        _ensure_kb(conn, kb_id)
    doc_id = str(uuid.uuid4())
    kb_dir = config.UPLOAD_DIR / kb_id
    kb_dir.mkdir(parents=True, exist_ok=True)
    stored_path = kb_dir / f"{doc_id}.md"
    raw_bytes = payload.content.encode("utf-8")
    stored_path.write_bytes(raw_bytes)
    file_hash = hashlib.sha256(raw_bytes).hexdigest()
    now = db.utc_now()

    with db.db_session() as conn:
        conn.execute(
            """
            INSERT INTO documents (
                id, kb_id, source_type, title, filename, file_ext, file_size, file_hash,
                stored_path, source_url, tag_id, parse_status, progress_stage, enable_status,
                created_at, updated_at
            ) VALUES (?, ?, 'manual', ?, ?, '.md', ?, ?, ?, '', ?, 'queued', '等待索引', 'enabled', ?, ?)
            """,
            (
                doc_id,
                kb_id,
                payload.title.strip(),
                f"{payload.title.strip()}.md",
                len(raw_bytes),
                file_hash,
                str(stored_path),
                payload.tag_id,
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
    ingest_worker.enqueue_document(doc_id)
    return dict(row)


@router.patch("/api/documents/{doc_id}")
def update_document(doc_id: str, payload: DocumentUpdate):
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="文档不存在。")
        cur = dict(row)
        conn.execute(
            "UPDATE documents SET title = ?, tag_id = ?, enable_status = ?, updated_at = ? WHERE id = ?",
            (
                payload.title.strip() if payload.title is not None else cur["title"],
                payload.tag_id if payload.tag_id is not None else cur["tag_id"],
                payload.enable_status if payload.enable_status is not None else cur["enable_status"],
                db.utc_now(),
                doc_id,
            ),
        )
        updated = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        return dict(updated)


@router.post("/api/documents/{doc_id}/reparse")
def reparse_document(doc_id: str):
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="文档不存在。")
    ingest_worker.enqueue_document(doc_id)
    return {"success": True}


@router.get("/api/documents/{doc_id}/download")
def download_document(doc_id: str):
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="文档不存在。")
        d = dict(row)
    path = Path(d["stored_path"])
    if not d["stored_path"] or not path.is_file():
        raise HTTPException(status_code=404, detail="原文件不存在。")
    return FileResponse(path=str(path), filename=d["filename"] or path.name)


@router.delete("/api/documents/{doc_id}")
def delete_document(doc_id: str):
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="文档不存在。")
        stored = row["stored_path"]
        db.delete_doc_fts(conn, doc_id)
        conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
    if stored:
        Path(stored).unlink(missing_ok=True)
    return {"success": True}


# --- FAQ Knowledge Base Endpoints ---

def _serialize_faq(row) -> dict:
    d = dict(row)
    return {
        "id": d["id"],
        "kb_id": d["kb_id"],
        "doc_id": d["doc_id"],
        "question": d["content"],
        "similar_questions": db.json_loads_safe(d["similar_questions_json"], []),
        "answer": d["answer_content"],
        "tag_id": d["section_title"],
        "enable_status": d["enable_status"],
        "created_at": d["created_at"],
        "updated_at": d["updated_at"],
    }


@router.get("/api/kbs/{kb_id}/faq")
def list_faq(kb_id: str, q: str = ""):
    with db.db_session() as conn:
        _ensure_kb(conn, kb_id)
        sql = "SELECT * FROM chunks WHERE kb_id = ? AND chunk_type = 'faq'"
        params: list = [kb_id]
        if q.strip():
            sql += " AND (content LIKE ? OR answer_content LIKE ? OR similar_questions_json LIKE ?)"
            like = f"%{q.strip()}%"
            params.extend([like, like, like])
        sql += " ORDER BY created_at DESC"
        rows = conn.execute(sql, params).fetchall()
        return [_serialize_faq(r) for r in rows]


@router.post("/api/kbs/{kb_id}/faq")
def create_faq(kb_id: str, payload: FaqItemCreate):
    with db.db_session() as conn:
        _ensure_kb(conn, kb_id)
        doc_id = _ensure_faq_container_doc(conn, kb_id)
        cid = str(uuid.uuid4())
        now = db.utc_now()
        sims = [s.strip() for s in payload.similar_questions if s.strip()]
        conn.execute(
            """
            INSERT INTO chunks (
                id, kb_id, doc_id, chunk_index, chunk_type, parent_chunk_id,
                content, tokenized_content, answer_content, similar_questions_json,
                page_no, section_title, source_type, enable_status, created_at, updated_at
            ) VALUES (?, ?, ?, 0, 'faq', '', ?, '', ?, ?, 0, ?, 'text', ?, ?, ?)
            """,
            (
                cid,
                kb_id,
                doc_id,
                payload.question.strip(),
                payload.answer.strip(),
                json.dumps(sims, ensure_ascii=False),
                payload.tag_id,
                payload.enable_status,
                now,
                now,
            ),
        )
    text_for_index = "\n".join([payload.question.strip(), *sims])
    ingest_worker.index_single_chunk_sync(kb_id, doc_id, cid, text_for_index)
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM chunks WHERE id = ?", (cid,)).fetchone()
        return _serialize_faq(row)


@router.patch("/api/faq/{faq_id}")
def update_faq(faq_id: str, payload: FaqItemUpdate):
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM chunks WHERE id = ? AND chunk_type = 'faq'", (faq_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="FAQ 条目不存在。")
        cur = dict(row)
        question = payload.question.strip() if payload.question is not None else cur["content"]
        sims = (
            [s.strip() for s in payload.similar_questions if s.strip()]
            if payload.similar_questions is not None
            else db.json_loads_safe(cur["similar_questions_json"], [])
        )
        answer = payload.answer.strip() if payload.answer is not None else cur["answer_content"]
        tag_id = payload.tag_id if payload.tag_id is not None else cur["section_title"]
        enable_status = payload.enable_status if payload.enable_status is not None else cur["enable_status"]
        conn.execute(
            """
            UPDATE chunks
            SET content = ?, answer_content = ?, similar_questions_json = ?, section_title = ?, enable_status = ?, updated_at = ?
            WHERE id = ?
            """,
            (question, answer, json.dumps(sims, ensure_ascii=False), tag_id, enable_status, db.utc_now(), faq_id),
        )
    ingest_worker.index_single_chunk_sync(cur["kb_id"], cur["doc_id"], faq_id, "\n".join([question, *sims]))
    with db.db_session() as conn:
        updated = conn.execute("SELECT * FROM chunks WHERE id = ?", (faq_id,)).fetchone()
        return _serialize_faq(updated)


@router.delete("/api/faq/{faq_id}")
def delete_faq(faq_id: str):
    with db.db_session() as conn:
        db.delete_chunk_fts(conn, faq_id)
        conn.execute("DELETE FROM chunks WHERE id = ? AND chunk_type = 'faq'", (faq_id,))
    return {"success": True}


@router.post("/api/kbs/{kb_id}/faq/import")
async def import_faq(kb_id: str, file: UploadFile = File(...)):
    with db.db_session() as conn:
        _ensure_kb(conn, kb_id)
        doc_id = _ensure_faq_container_doc(conn, kb_id)

    raw = await file.read()
    ext = Path(file.filename or "").suffix.lower()
    items: list[tuple[str, list[str], str]] = []

    if ext == ".json":
        data = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(data, list):
            raise HTTPException(status_code=400, detail="JSON 导入格式必须为数组。")
        for row in data:
            if not isinstance(row, dict):
                continue
            q = str(row.get("question") or row.get("标准问题") or "").strip()
            a = str(row.get("answer") or row.get("标准答案") or "").strip()
            sims = row.get("similar_questions") or row.get("相似问题") or []
            if isinstance(sims, str):
                sims = [s.strip() for s in sims.splitlines() if s.strip()]
            if q and a:
                items.append((q, [str(s).strip() for s in sims if str(s).strip()], a))
    elif ext == ".csv":
        text = raw.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        for row in reader:
            q = (row.get("question") or row.get("标准问题") or row.get("问题") or "").strip()
            a = (row.get("answer") or row.get("标准答案") or row.get("答案") or "").strip()
            sim_raw = (row.get("similar_questions") or row.get("相似问题") or "").strip()
            sims = [s.strip() for s in sim_raw.replace("；", ";").split(";") if s.strip()]
            if q and a:
                items.append((q, sims, a))
    elif ext == ".xlsx":
        wb = load_workbook(filename=io.BytesIO(raw), read_only=True, data_only=True)
        try:
            ws = wb.active
            rows = list(ws.iter_rows(values_only=True))
            if rows:
                headers = [str(h or "").strip() for h in rows[0]]
                for r in rows[1:]:
                    rmap = {headers[i]: str(r[i] or "").strip() for i in range(min(len(headers), len(r)))}
                    q = rmap.get("question") or rmap.get("标准问题") or rmap.get("问题") or ""
                    a = rmap.get("answer") or rmap.get("标准答案") or rmap.get("答案") or ""
                    sim_raw = rmap.get("similar_questions") or rmap.get("相似问题") or ""
                    sims = [s.strip() for s in sim_raw.replace("；", ";").split(";") if s.strip()]
                    if q and a:
                        items.append((q, sims, a))
        finally:
            wb.close()
    else:
        raise HTTPException(status_code=400, detail="仅支持 .json / .csv / .xlsx 格式导入 FAQ。")

    if not items:
        raise HTTPException(status_code=400, detail="未在文件中解析到有效的问答条目。")

    now = db.utc_now()
    created_ids: list[tuple[str, str]] = []
    with db.db_session() as conn:
        for q, sims, a in items:
            cid = str(uuid.uuid4())
            conn.execute(
                """
                INSERT INTO chunks (
                    id, kb_id, doc_id, chunk_index, chunk_type, parent_chunk_id,
                    content, tokenized_content, answer_content, similar_questions_json,
                    page_no, section_title, source_type, enable_status, created_at, updated_at
                ) VALUES (?, ?, ?, 0, 'faq', '', ?, '', ?, ?, 0, '', 'text', 'enabled', ?, ?)
                """,
                (cid, kb_id, doc_id, q, a, json.dumps(sims, ensure_ascii=False), now, now),
            )
            created_ids.append((cid, "\n".join([q, *sims])))

    for cid, text_idx in created_ids:
        ingest_worker.index_single_chunk_sync(kb_id, doc_id, cid, text_idx)

    return {"imported": len(created_ids)}


@router.get("/api/kbs/{kb_id}/faq/export")
def export_faq(kb_id: str):
    with db.db_session() as conn:
        _ensure_kb(conn, kb_id)
        rows = conn.execute(
            "SELECT * FROM chunks WHERE kb_id = ? AND chunk_type = 'faq' ORDER BY created_at DESC",
            (kb_id,),
        ).fetchall()
    data = [_serialize_faq(r) for r in rows]
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    return Response(
        content=payload.encode("utf-8"),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="faq-export.json"'},
    )
