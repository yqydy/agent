"""Knowledge base CRUD, tags, pinning, and reindexing."""
from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException

from .. import config, db
from ..schemas import DocFolderCreate, DocFolderRename, KbCreate, KbUpdate, TagCreate
from ..services import embedding, ingest_worker, profile_service

router = APIRouter(prefix="/api/kbs", tags=["knowledge_bases"])


def _normalize_folder_path(raw: str) -> str:
    clean = "/" + "/".join(p.strip() for p in (raw or "").replace("\\", "/").split("/") if p.strip() and p.strip() not in (".", ".."))
    return clean or "/"


def _serialize_kb(conn, row) -> dict:
    d = dict(row)
    kb_id = d["id"]
    doc_cnt = conn.execute("SELECT COUNT(*) FROM documents WHERE kb_id = ? AND source_type != 'faq'", (kb_id,)).fetchone()[0]
    chunk_cnt = conn.execute(
        "SELECT COUNT(*) FROM chunks WHERE kb_id = ? AND chunk_type IN ('text','faq')",
        (kb_id,),
    ).fetchone()[0]
    wiki_cnt = conn.execute("SELECT COUNT(*) FROM wiki_pages WHERE kb_id = ?", (kb_id,)).fetchone()[0]
    graph_cnt = conn.execute("SELECT COUNT(*) FROM graph_entities WHERE kb_id = ?", (kb_id,)).fetchone()[0]
    image_cnt = conn.execute("SELECT COUNT(*) FROM chunk_images WHERE kb_id = ?", (kb_id,)).fetchone()[0]
    tags = [dict(t) for t in conn.execute("SELECT * FROM knowledge_tags WHERE kb_id = ? ORDER BY created_at", (kb_id,)).fetchall()]
    indexing_cfg = {**config.DEFAULT_INDEXING, **db.json_loads_safe(d["indexing_config_json"], {})}

    # Compute KB readiness & dimension consistency
    emb_id = d.get("embedding_model_id") or ""
    emb_row = embedding.resolve(conn, emb_id)
    missing: list[str] = []
    if indexing_cfg.get("vector_enabled", True) and not emb_row:
        missing.append("未配置 Embedding 向量模型")
    if (indexing_cfg.get("graph_enabled") or db.json_loads_safe(d.get("extract_config_json"), {}).get("enabled")) and not conn.execute("SELECT id FROM models WHERE type = 'chat' LIMIT 1").fetchone():
        missing.append("开启了图谱抽取但未配置对话模型")

    existing_dims = embedding.dimensions(conn, kb_id)
    cur_dim = int((emb_row or {}).get("dimension") or d.get("embedding_dimension") or 0)
    dim_mismatch = bool(indexing_cfg["vector_enabled"] and
                        (len(existing_dims) > 1 or (cur_dim and existing_dims - {cur_dim})))
    if dim_mismatch:
        missing.append("向量维度不一致，请重建全库索引")

    return {
        "id": d["id"],
        "name": d["name"],
        "description": d["description"],
        "kb_type": d["kb_type"],
        "embedding_model_id": d["embedding_model_id"],
        "chat_model_id": d["chat_model_id"],
        "vlm_model_id": d["vlm_model_id"],
        "embedding_dimension": cur_dim,
        "index_status": d["index_status"],
        "index_error": d["index_error"],
        "embedding_locked": bool(existing_dims and emb_row),
        "is_initialized": bool(d.get("is_initialized", 1)),
        "readiness": {
            "ready": len(missing) == 0,
            "missing": missing,
            "dimension_mismatch": dim_mismatch,
        },
        "chunking_config": db.json_loads_safe(d["chunking_config_json"], config.DEFAULT_CHUNKING),
        "indexing_config": indexing_cfg,
        "ocr_config": db.json_loads_safe(d["ocr_config_json"], config.DEFAULT_OCR),
        "question_gen_config": db.json_loads_safe(d["question_gen_config_json"], config.DEFAULT_QUESTION_GEN),
        "wiki_config": db.json_loads_safe(d.get("wiki_config_json"), config.DEFAULT_WIKI_CONFIG),
        "extract_config": db.json_loads_safe(d.get("extract_config_json"), config.DEFAULT_EXTRACT_CONFIG),
        "auto_tag_config": db.json_loads_safe(d.get("auto_tag_config_json"), config.DEFAULT_AUTO_TAG_CONFIG),
        "profile_config": db.json_loads_safe(d.get("profile_config_json"), config.DEFAULT_PROFILE_CONFIG),
        "generated_profile": d.get("generated_profile") or "",
        "is_pinned": bool(d["is_pinned"]),
        "pinned_at": d["pinned_at"],
        "document_count": int(doc_cnt),
        "chunk_count": int(chunk_cnt),
        "wiki_page_count": int(wiki_cnt),
        "graph_entity_count": int(graph_cnt),
        "image_count": int(image_cnt),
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
        model = embedding.resolve(conn, payload.embedding_model_id)
        if payload.embedding_model_id and not model:
            raise HTTPException(400, "指定的向量模型不存在或类型错误。")
        emb_dim = model["dimension"] if model else 0

        conn.execute(
            """
            INSERT INTO knowledge_bases (
                id, name, description, kb_type, embedding_model_id, chat_model_id, vlm_model_id,
                embedding_dimension, is_initialized,
                chunking_config_json, indexing_config_json, ocr_config_json, question_gen_config_json,
                wiki_config_json, extract_config_json, auto_tag_config_json, profile_config_json,
                is_pinned, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (
                kb_id,
                payload.name.strip(),
                payload.description.strip(),
                payload.kb_type,
                model["id"] if model and payload.indexing_config.vector_enabled else payload.embedding_model_id,
                payload.chat_model_id,
                payload.vlm_model_id,
                emb_dim,
                1 if payload.is_initialized else 0,
                json.dumps(payload.chunking_config.model_dump(), ensure_ascii=False),
                json.dumps(payload.indexing_config.model_dump(), ensure_ascii=False),
                json.dumps(payload.ocr_config.model_dump(), ensure_ascii=False),
                json.dumps(payload.question_gen_config.model_dump(), ensure_ascii=False),
                json.dumps(payload.wiki_config.model_dump(), ensure_ascii=False),
                json.dumps(payload.extract_config.model_dump(), ensure_ascii=False),
                json.dumps(payload.auto_tag_config.model_dump(), ensure_ascii=False),
                json.dumps(payload.profile_config.model_dump(), ensure_ascii=False),
                now,
                now,
            ),
        )
        for tname in payload.preset_tags:
            tn = tname.strip()
            if tn:
                conn.execute(
                    "INSERT OR IGNORE INTO knowledge_tags (id, kb_id, name, color, created_at) VALUES (?, ?, ?, '#b42828', ?)",
                    (str(uuid.uuid4()), kb_id, tn, now),
                )
        for idx, wfname in enumerate(payload.preset_wiki_folders):
            wn = wfname.strip()
            if wn:
                conn.execute(
                    "INSERT INTO wiki_folders (id, kb_id, parent_id, name, sort_order, created_at, updated_at) VALUES (?, ?, '', ?, ?, ?, ?)",
                    (str(uuid.uuid4()), kb_id, wn, idx, now, now),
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
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="知识库不存在。")
        cur = dict(row)
        model_id = cur["embedding_model_id"]
        if payload.embedding_model_id is not None and model_id != payload.embedding_model_id:
            if model_id and embedding.resolve(conn, model_id) and embedding.dimensions(conn, kb_id):
                raise HTTPException(409, "知识库已有向量，不能直接更换模型。请新建知识库并重新导入。")
            model = embedding.resolve(conn, payload.embedding_model_id)
            if payload.embedding_model_id and not model:
                raise HTTPException(400, "指定的向量模型不存在或类型错误。")
            model_id = payload.embedding_model_id
            conn.execute("UPDATE knowledge_bases SET embedding_dimension=? WHERE id=?",
                         (model["dimension"] if model else 0, kb_id))
        conn.execute(
            """
            UPDATE knowledge_bases
            SET name = ?, description = ?, embedding_model_id = ?, chat_model_id = ?, vlm_model_id = ?,
                is_initialized = ?,
                chunking_config_json = ?, indexing_config_json = ?, ocr_config_json = ?, question_gen_config_json = ?,
                wiki_config_json = ?, extract_config_json = ?, auto_tag_config_json = ?, profile_config_json = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                payload.name.strip() if payload.name is not None else cur["name"],
                payload.description.strip() if payload.description is not None else cur["description"],
                model_id,
                payload.chat_model_id if payload.chat_model_id is not None else cur["chat_model_id"],
                payload.vlm_model_id if payload.vlm_model_id is not None else cur["vlm_model_id"],
                (1 if payload.is_initialized else 0) if payload.is_initialized is not None else cur.get("is_initialized", 1),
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
                json.dumps(payload.wiki_config.model_dump(), ensure_ascii=False)
                if payload.wiki_config is not None
                else cur.get("wiki_config_json", "{}"),
                json.dumps(payload.extract_config.model_dump(), ensure_ascii=False)
                if payload.extract_config is not None
                else cur.get("extract_config_json", "{}"),
                json.dumps(payload.auto_tag_config.model_dump(), ensure_ascii=False)
                if payload.auto_tag_config is not None
                else cur.get("auto_tag_config_json", "{}"),
                json.dumps(payload.profile_config.model_dump(), ensure_ascii=False)
                if payload.profile_config is not None
                else cur.get("profile_config_json", "{}"),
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
        db.delete_kb_wiki_fts(conn, kb_id)
        conn.execute("DELETE FROM knowledge_bases WHERE id = ?", (kb_id,))
    kb_upload_dir = config.UPLOAD_DIR / kb_id
    if kb_upload_dir.exists():
        shutil.rmtree(kb_upload_dir, ignore_errors=True)
    kb_img_dir = config.IMAGE_DIR / kb_id
    if kb_img_dir.exists():
        shutil.rmtree(kb_img_dir, ignore_errors=True)
    return {"success": True}


@router.post("/{kb_id}/profile/generate")
async def generate_kb_profile(kb_id: str):
    try:
        profile = await profile_service.generate_kb_profile(kb_id)
        return {"generated_profile": profile}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/{kb_id}/folders")
def list_doc_folders(kb_id: str):
    with db.db_session() as conn:
        if not conn.execute("SELECT id FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone():
            raise HTTPException(status_code=404, detail="知识库不存在。")
        rows = conn.execute("SELECT * FROM doc_folders WHERE kb_id = ? ORDER BY path ASC", (kb_id,)).fetchall()
        return [dict(r) for r in rows]


@router.post("/{kb_id}/folders")
def create_doc_folder(kb_id: str, payload: DocFolderCreate):
    parent = _normalize_folder_path(payload.parent_path)
    name = payload.name.strip().replace("/", "-")
    if not name:
        raise HTTPException(status_code=400, detail="文件夹名称不能为空。")
    path = f"{parent.rstrip('/')}/{name}" if parent != "/" else f"/{name}"
    fid = str(uuid.uuid4())
    now = db.utc_now()
    with db.db_session() as conn:
        if not conn.execute("SELECT id FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone():
            raise HTTPException(status_code=404, detail="知识库不存在。")
        exists = conn.execute("SELECT id FROM doc_folders WHERE kb_id = ? AND path = ?", (kb_id, path)).fetchone()
        if exists:
            raise HTTPException(status_code=400, detail="同名文件夹已存在。")
        conn.execute(
            "INSERT INTO doc_folders (id, kb_id, path, name, parent_path, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (fid, kb_id, path, name, parent, now),
        )
        return dict(conn.execute("SELECT * FROM doc_folders WHERE id = ?", (fid,)).fetchone())


@router.patch("/folders/{folder_id}")
def rename_doc_folder(folder_id: str, payload: DocFolderRename):
    new_name = payload.name.strip().replace("/", "-")
    if not new_name:
        raise HTTPException(status_code=400, detail="文件夹名称不能为空。")
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM doc_folders WHERE id = ?", (folder_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="文件夹不存在。")
        cur = dict(row)
        old_path = cur["path"]
        parent = cur["parent_path"]
        new_path = f"{parent.rstrip('/')}/{new_name}" if parent != "/" else f"/{new_name}"
        if new_path != old_path:
            if conn.execute("SELECT id FROM doc_folders WHERE kb_id = ? AND path = ?", (cur["kb_id"], new_path)).fetchone():
                raise HTTPException(status_code=400, detail="目标路径已存在。")
            conn.execute("UPDATE doc_folders SET path = ?, name = ? WHERE id = ?", (new_path, new_name, folder_id))
            # Update child folders & documents recursively
            children = conn.execute("SELECT id, path, parent_path FROM doc_folders WHERE kb_id = ? AND path LIKE ?", (cur["kb_id"], f"{old_path}/%")).fetchall()
            for ch in children:
                cp = new_path + ch["path"][len(old_path):]
                cpp = new_path + ch["parent_path"][len(old_path):] if ch["parent_path"].startswith(old_path) else ch["parent_path"]
                conn.execute("UPDATE doc_folders SET path = ?, parent_path = ? WHERE id = ?", (cp, cpp, ch["id"]))
            docs = conn.execute("SELECT id, folder_path FROM documents WHERE kb_id = ? AND (folder_path = ? OR folder_path LIKE ?)", (cur["kb_id"], old_path, f"{old_path}/%")).fetchall()
            for d in docs:
                dp = new_path + d["folder_path"][len(old_path):]
                conn.execute("UPDATE documents SET folder_path = ? WHERE id = ?", (dp, d["id"]))
        return dict(conn.execute("SELECT * FROM doc_folders WHERE id = ?", (folder_id,)).fetchone())


@router.delete("/folders/{folder_id}")
def delete_doc_folder(folder_id: str):
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM doc_folders WHERE id = ?", (folder_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="文件夹不存在。")
        kb_id, path, parent = row["kb_id"], row["path"], row["parent_path"]
        conn.execute("UPDATE documents SET folder_path = ? WHERE kb_id = ? AND (folder_path = ? OR folder_path LIKE ?)", (parent, kb_id, path, f"{path}/%"))
        conn.execute("DELETE FROM doc_folders WHERE kb_id = ? AND (id = ? OR path LIKE ?)", (kb_id, folder_id, f"{path}/%"))
    return {"success": True}


@router.post("/{kb_id}/reindex")
def reindex_kb(kb_id: str):
    with db.db_session() as conn:
        row = conn.execute("SELECT id FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="知识库不存在。")
    try:
        count = ingest_worker.enqueue_kb_reindex(kb_id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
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
        for doc in conn.execute("SELECT id,tag_id,tag_ids_json FROM documents WHERE tag_id=? OR tag_ids_json LIKE ?", (tag_id, f'%"{tag_id}"%')):
            tags = [t for t in db.json_loads_safe(doc["tag_ids_json"], []) if t != tag_id]
            conn.execute("UPDATE documents SET tag_id=?,tag_ids_json=? WHERE id=?",
                         (tags[0] if tags else "", json.dumps(tags), doc["id"]))
        conn.execute("UPDATE chunks SET section_title='' WHERE chunk_type='faq' AND section_title=?", (tag_id,))
        conn.execute("DELETE FROM knowledge_tags WHERE id = ?", (tag_id,))
    return {"success": True}
