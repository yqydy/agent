"""Multimodal extracted images gallery & serving endpoints."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from .. import db

router = APIRouter(tags=["images"])


@router.get("/api/kbs/{kb_id}/images")
def list_kb_images(kb_id: str, doc_id: str = ""):
    with db.db_session() as conn:
        if not conn.execute("SELECT id FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone():
            raise HTTPException(status_code=404, detail="知识库不存在。")
        sql = """
            SELECT ci.*, d.title AS doc_title, d.filename
            FROM chunk_images ci
            JOIN documents d ON d.id = ci.doc_id
            WHERE ci.kb_id = ?
        """
        params: list = [kb_id]
        if doc_id.strip():
            sql += " AND ci.doc_id = ?"
            params.append(doc_id.strip())
        sql += " ORDER BY ci.created_at DESC, ci.page_no ASC"
        rows = conn.execute(sql, params).fetchall()
    return [
        {
            "id": r["id"],
            "kb_id": r["kb_id"],
            "doc_id": r["doc_id"],
            "doc_title": r["doc_title"],
            "filename": r["filename"],
            "page_no": r["page_no"],
            "mime_type": r["mime_type"],
            "width": r["width"],
            "height": r["height"],
            "ocr_text": r["ocr_text"],
            "caption": r["caption"],
            "url": f"/api/images/{r['id']}/raw",
            "created_at": r["created_at"],
        }
        for r in rows
    ]


@router.get("/api/images/{image_id}/raw")
def get_image_raw(image_id: str):
    with db.db_session() as conn:
        row = conn.execute("SELECT file_path, mime_type FROM chunk_images WHERE id = ?", (image_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="图片不存在。")
    path = Path(row["file_path"])
    if not path.is_file():
        raise HTTPException(status_code=404, detail="图片文件缺失。")
    return FileResponse(path=str(path), media_type=row["mime_type"] or "image/png")


@router.delete("/api/images/{image_id}")
def delete_image(image_id: str):
    with db.db_session() as conn:
        row = conn.execute("SELECT file_path FROM chunk_images WHERE id = ?", (image_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="图片不存在。")
        file_path = row["file_path"]
        conn.execute("DELETE FROM chunk_images WHERE id = ?", (image_id,))
    if file_path:
        Path(file_path).unlink(missing_ok=True)
    return {"success": True}
