"""Background ingestion queue: parse -> OCR -> chunk -> question_gen -> embed -> SQLite + FTS5."""
from __future__ import annotations

import json
import shutil
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

from .. import config, db
from ..parsers import document_parser
from . import chunk_snapshot, chunker, document_scope, embedding, graph_service, model_client, profile_service, reindex

_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="kb-ingest")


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


def _update_doc_status(
    doc_id: str,
    parse_status: str,
    progress_stage: str = "",
    error_message: str = "",
    chunk_count: int | None = None,
    ocr_pages: int | None = None,
    summary: str | None = None,
) -> None:
    now = db.utc_now()
    with db.db_session() as conn:
        fields = ["parse_status = ?", "progress_stage = ?", "error_message = ?", "updated_at = ?"]
        vals: list[Any] = [parse_status, progress_stage, error_message, now]
        if chunk_count is not None:
            fields.append("chunk_count = ?")
            vals.append(chunk_count)
        if ocr_pages is not None:
            fields.append("ocr_pages = ?")
            vals.append(ocr_pages)
        if summary is not None:
            fields.append("summary = ?")
            vals.append(summary)
        vals.append(doc_id)
        conn.execute(f"UPDATE documents SET {', '.join(fields)} WHERE id = ?", vals)


def _generate_questions_for_chunk(
    chat_cfg: dict[str, Any],
    doc_title: str,
    content: str,
    count: int,
) -> list[str]:
    prompt = (
        f"你是检索优化助手。请根据下方文档片段（文档名：{doc_title}），生成 {count} 个用户最可能提问的问题。\n"
        "要求：\n"
        "1. 每个问题必须独立完整，不使用“它/该文件/上面”等代词。\n"
        "2. 聚焦片段中的核心主题、流程、条件或结论。\n"
        "3. 每行输出一个问题，不要序号或前缀。\n\n"
        f"片段内容：\n{content[:1800]}"
    )
    try:
        raw = model_client.chat_completion_sync(
            chat_cfg,
            [{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=300,
            timeout=45.0,
        )
    except Exception:
        return []
    lines = [line.strip().lstrip("-•0123456789.、) ") for line in raw.splitlines()]
    return [line for line in lines if len(line) >= 4][:count]


def _generate_summary(chat_cfg: dict[str, Any], doc_title: str, text_head: str) -> str:
    try:
        return model_client.chat_completion_sync(
            chat_cfg,
            [
                {
                    "role": "user",
                    "content": f"请用 2-3 句中文概括文档《{doc_title}》的核心主题与适用范围：\n\n{text_head[:4000]}",
                }
            ],
            temperature=0.2,
            max_tokens=256,
            timeout=45.0,
        ).strip()
    except Exception:
        return ""


def process_document_sync(doc_id: str) -> None:
    """Run the complete parsing, OCR, chunking, question generation, and indexing pipeline."""
    with db.db_session() as conn:
        doc = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if not doc:
            return
        kb = conn.execute("SELECT * FROM knowledge_bases WHERE id = ?", (doc["kb_id"],)).fetchone()
        if not kb:
            return
        doc_d = dict(doc)
        kb_d = dict(kb)

        chunking_cfg = db.json_loads_safe(kb_d["chunking_config_json"], {})
        indexing_cfg = db.json_loads_safe(kb_d["indexing_config_json"], {})
        ocr_cfg = db.json_loads_safe(kb_d["ocr_config_json"], {})
        qgen_cfg = db.json_loads_safe(kb_d["question_gen_config_json"], {})
        extract_cfg = db.json_loads_safe(kb_d.get("extract_config_json"), {})
        auto_tag_cfg = db.json_loads_safe(kb_d.get("auto_tag_config_json"), {})
        profile_cfg = db.json_loads_safe(kb_d.get("profile_config_json"), {})

        emb_cfg = embedding.resolve(conn, kb_d["embedding_model_id"])
        chat_cfg = _get_model_cfg(conn, kb_d.get("chat_model_id", ""), "chat")
        vlm_model_id = ocr_cfg.get("vlm_model_id") or kb_d.get("vlm_model_id", "")
        vlm_cfg = _get_model_cfg(conn, vlm_model_id, "vlm")

    kb_id = kb_d["id"]
    vector_enabled = bool(indexing_cfg.get("vector_enabled", True))
    keyword_enabled = bool(indexing_cfg.get("keyword_enabled", True))
    graph_enabled = bool(indexing_cfg.get("graph_enabled", False)) and bool(extract_cfg.get("enabled", False))

    try:
        if vector_enabled and not emb_cfg:
            raise ValueError("当前知识库开启了向量索引，请先在「模型设置」配置 Embedding 向量模型。")

        _update_doc_status(doc_id, "parsing", "正在读取并解析文档内容")

        def on_ocr_progress(stage: str, _count: int) -> None:
            _update_doc_status(doc_id, "ocr", stage)

        ocr_pages = 0
        segments: list[document_parser.ParsedSegment] = []
        extracted_images: list[document_parser.ExtractedImage] = []
        source_type = doc_d["source_type"]

        if source_type == "file":
            stored = Path(doc_d["stored_path"])
            if not stored.is_file():
                raise ValueError("原始文件不存在，无法解析。")
            segments, ocr_pages, extracted_images = document_parser.parse_file_with_images(
                stored,
                doc_d["file_ext"],
                ocr_engine=ocr_cfg.get("engine", "rapidocr"),
                vlm_model_cfg=vlm_cfg,
                progress_cb=on_ocr_progress,
            )
        elif source_type == "url":
            _update_doc_status(doc_id, "parsing", "正在抓取网页正文")
            fetched_title, text = document_parser.fetch_url_content(doc_d["source_url"])
            segments = [document_parser.ParsedSegment(page_no=1, section_title=fetched_title, text=text, source_type="text")]
        elif source_type == "manual":
            stored = Path(doc_d["stored_path"])
            text = stored.read_text(encoding="utf-8") if stored.is_file() else ""
            if text.strip():
                segments = [document_parser.ParsedSegment(page_no=1, section_title=doc_d["title"], text=text, source_type="text")]
        elif source_type == "faq":
            # FAQ docs manage chunks directly; reindex existing FAQ chunks if requested
            _reindex_existing_chunks_sync(doc_id, kb_id, emb_cfg, vector_enabled, keyword_enabled)
            return

        if not segments:
            raise ValueError("未能从文档中提取到有效文本内容（如果是扫描件请确认 OCR 已开启）。")

        _update_doc_status(doc_id, "chunking", "正在智能分段", ocr_pages=ocr_pages)
        items = chunker.chunk_segments(
            segments,
            chunk_size=int(chunking_cfg.get("chunk_size", 512)),
            chunk_overlap=int(chunking_cfg.get("chunk_overlap", 50)),
            split_markers=chunking_cfg.get("split_markers") or ["\n\n", "\n", "。"],
            keep_separator=bool(chunking_cfg.get("keep_separator", True)),
        )
        if not items:
            raise ValueError("文档分块结果为空。")

        summary_text = ""
        doc_profile: dict[str, Any] = {}
        full_head = "\n".join(s.text for s in segments)[:4000]
        if chat_cfg:
            summary_text = _generate_summary(chat_cfg, doc_d["title"], full_head)
            if profile_cfg.get("enabled", True):
                doc_profile = profile_service.generate_doc_profile_sync(chat_cfg, doc_d["title"], full_head)

        # Optional LLM question generation per chunk
        qgen_enabled = bool(qgen_cfg.get("enabled", False))
        qgen_count = int(qgen_cfg.get("question_count", 3))
        generated_records: list[tuple[str, str, int, str, str]] = []  # (parent_id, question, page_no, section, src)
        chunk_rows: list[dict[str, Any]] = []
        now = db.utc_now()

        for idx, item in enumerate(items):
            cid = str(uuid.uuid4())
            chunk_rows.append(
                {
                    "id": cid,
                    "kb_id": kb_id,
                    "doc_id": doc_id,
                    "chunk_index": item.chunk_index,
                    "chunk_type": "text",
                    "parent_chunk_id": "",
                    "content": item.content,
                    "tokenized_content": db.tokenize_for_fts(item.content) if keyword_enabled else "",
                    "answer_content": "",
                    "similar_questions_json": "[]",
                    "page_no": item.page_no,
                    "section_title": item.section_title,
                    "source_type": item.source_type,
                    "enable_status": "enabled",
                    "created_at": now,
                    "updated_at": now,
                }
            )
            if qgen_enabled and chat_cfg:
                _update_doc_status(doc_id, "question_gen", f"正在生成检索问题 ({idx + 1}/{len(items)})", ocr_pages=ocr_pages)
                for q in _generate_questions_for_chunk(chat_cfg, doc_d["title"], item.content, qgen_count):
                    generated_records.append((cid, q, item.page_no, item.section_title, item.source_type))

        for q_offset, (parent_id, q_text, page_no, sec_title, src_type) in enumerate(generated_records):
            chunk_rows.append(
                {
                    "id": str(uuid.uuid4()),
                    "kb_id": kb_id,
                    "doc_id": doc_id,
                    "chunk_index": len(items) + q_offset,
                    "chunk_type": "generated_question",
                    "parent_chunk_id": parent_id,
                    "content": q_text,
                    "tokenized_content": db.tokenize_for_fts(q_text) if keyword_enabled else "",
                    "answer_content": "",
                    "similar_questions_json": "[]",
                    "page_no": page_no,
                    "section_title": sec_title,
                    "source_type": src_type,
                    "enable_status": "enabled",
                    "created_at": now,
                    "updated_at": now,
                }
            )

        for parent in chunk_rows[:len(items)]:
            for passage in chunker.search_passages(parent["content"], chunking_cfg):
                chunk_rows.append({**parent, "id": str(uuid.uuid4()), "parent_chunk_id": parent["id"],
                                   "chunk_type": "child", "content": passage,
                                   "tokenized_content": db.tokenize_for_fts(passage) if keyword_enabled else ""})

        # Generate embeddings
        vectors: np.ndarray | None = None
        if vector_enabled and emb_cfg:
            _update_doc_status(doc_id, "embedding", f"正在生成向量索引（共 {len(chunk_rows)} 条）", ocr_pages=ocr_pages)
            vectors = model_client.embed_texts_sync(emb_cfg, [row["content"] for row in chunk_rows])

        # Save extracted multimodal images
        img_dir = config.IMAGE_DIR / kb_id / doc_id
        if img_dir.exists():
            shutil.rmtree(img_dir, ignore_errors=True)
        saved_image_rows: list[tuple] = []
        if extracted_images:
            img_dir.mkdir(parents=True, exist_ok=True)
            for idx, im in enumerate(extracted_images):
                img_id = str(uuid.uuid4())
                ext_suffix = ".jpg" if "jpeg" in im.mime_type else (".webp" if "webp" in im.mime_type else ".png")
                img_path = img_dir / f"{idx:03d}_{img_id[:8]}{ext_suffix}"
                img_path.write_bytes(im.image_bytes)
                saved_image_rows.append(
                    (
                        img_id,
                        kb_id,
                        doc_id,
                        "",
                        im.page_no,
                        str(img_path),
                        im.mime_type,
                        im.width,
                        im.height,
                        im.ocr_text,
                        "",
                        now,
                    )
                )

        # Persist atomically
        with db.db_session() as conn:
            if vectors is not None:
                embedding.bind_for_write(conn, kb_id, emb_cfg, vectors.shape[1])
            document_scope.refresh(conn, doc_id, full_head)
            chunk_snapshot.capture(conn, doc_id)
            db.delete_doc_fts(conn, doc_id)
            conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
            conn.execute("DELETE FROM chunk_images WHERE doc_id = ?", (doc_id,))
            for i, row in enumerate(chunk_rows):
                emb_blob = None
                emb_dim = 0
                if vectors is not None and len(vectors) > i:
                    vec = np.asarray(vectors[i], dtype=np.float32)
                    emb_blob = vec.tobytes()
                    emb_dim = int(vec.shape[0])
                conn.execute(
                    """
                    INSERT INTO chunks (
                        id, kb_id, doc_id, chunk_index, chunk_type, parent_chunk_id,
                        content, tokenized_content, answer_content, similar_questions_json,
                        page_no, section_title, source_type, enable_status,
                        embedding, embedding_dim, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        row["id"],
                        row["kb_id"],
                        row["doc_id"],
                        row["chunk_index"],
                        row["chunk_type"],
                        row["parent_chunk_id"],
                        row["content"],
                        row["tokenized_content"],
                        row["answer_content"],
                        row["similar_questions_json"],
                        row["page_no"],
                        row["section_title"],
                        row["source_type"],
                        row["enable_status"],
                        emb_blob,
                        emb_dim,
                        row["created_at"],
                        row["updated_at"],
                    ),
                )
                if keyword_enabled and row["tokenized_content"]:
                    conn.execute("INSERT INTO chunks_fts(chunk_id,kb_id,doc_id,tokenized_content) VALUES(?,?,?,?)",
                                 (row["id"], kb_id, doc_id, row["tokenized_content"]))

            for img_row in saved_image_rows:
                conn.execute(
                    """
                    INSERT INTO chunk_images (
                        id, kb_id, doc_id, chunk_id, page_no, file_path, mime_type,
                        width, height, ocr_text, caption, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    img_row,
                )

            conn.execute(
                """
                UPDATE documents
                SET parse_status = 'completed', progress_stage = '解析入库完成',
                    error_message = '', chunk_count = ?, ocr_pages = ?, summary = ?, profile_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (len(items), ocr_pages, summary_text, json.dumps(doc_profile, ensure_ascii=False), db.utc_now(), doc_id),
            )

        # Post-commit optional enrichments: Auto-Tagging & Graph Extraction
        if auto_tag_cfg.get("enabled", False) and not doc_d.get("tag_id"):
            profile_service.auto_tag_document_sync(kb_id, doc_id, doc_d["title"], full_head)

        if graph_enabled and chat_cfg:
            try:
                _update_doc_status(doc_id, "completed", "正在抽取知识图谱", chunk_count=len(items), ocr_pages=ocr_pages, summary=summary_text)
                graph_service.extract_graph_for_doc_sync(kb_id, doc_id)
                _update_doc_status(doc_id, "completed", "解析入库完成", chunk_count=len(items), ocr_pages=ocr_pages, summary=summary_text)
            except Exception:
                _update_doc_status(doc_id, "completed", "解析入库完成（图谱抽取跳过）", chunk_count=len(items), ocr_pages=ocr_pages, summary=summary_text)
    except Exception as exc:
        _update_doc_status(doc_id, "failed", "解析失败", str(exc) or "未知错误")


def _reindex_existing_chunks_sync(
    doc_id: str,
    kb_id: str,
    emb_cfg: dict[str, Any] | None,
    vector_enabled: bool,
    keyword_enabled: bool,
) -> None:
    with db.db_session() as conn:
        rows = conn.execute(
            "SELECT id, content, similar_questions_json, chunk_type FROM chunks WHERE doc_id = ? ORDER BY chunk_index",
            (doc_id,),
        ).fetchall()
    if not rows:
        _update_doc_status(doc_id, "completed", "无分段需重建", chunk_count=0)
        return
    texts = []
    for r in rows:
        if r["chunk_type"] == "faq":
            sims = db.json_loads_safe(r["similar_questions_json"], [])
            texts.append("\n".join([r["content"], *sims]))
        else:
            texts.append(r["content"])
    vectors: np.ndarray | None = None
    if vector_enabled and emb_cfg:
        _update_doc_status(doc_id, "embedding", f"正在重建向量索引（{len(rows)} 条）")
        vectors = model_client.embed_texts_sync(emb_cfg, texts)
    with db.db_session() as conn:
        if vectors is not None:
            embedding.bind_for_write(conn, kb_id, emb_cfg, vectors.shape[1])
        db.delete_doc_fts(conn, doc_id)
        for i, r in enumerate(rows):
            tok = db.tokenize_for_fts(texts[i]) if keyword_enabled else ""
            emb_blob = None
            emb_dim = 0
            if vectors is not None and len(vectors) > i:
                vec = np.asarray(vectors[i], dtype=np.float32)
                emb_blob = vec.tobytes()
                emb_dim = int(vec.shape[0])
            conn.execute(
                "UPDATE chunks SET tokenized_content = ?, embedding = ?, embedding_dim = ?, updated_at = ? WHERE id = ?",
                (tok, emb_blob, emb_dim, db.utc_now(), r["id"]),
            )
            if tok:
                db.sync_chunk_fts(conn, r["id"], kb_id, doc_id, tok)
        conn.execute(
            "UPDATE documents SET parse_status = 'completed', progress_stage = '索引重建完成', error_message = '', updated_at = ? WHERE id = ?",
            (db.utc_now(), doc_id),
        )


def index_single_chunk_sync(kb_id: str, doc_id: str, chunk_id: str, text_for_index: str) -> None:
    """Recompute FTS5 tokens and embedding vector for a single edited/created chunk or FAQ item."""
    with db.db_session() as conn:
        kb = conn.execute("SELECT * FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone()
        if not kb:
            return
        kb_d = dict(kb)
        indexing_cfg = db.json_loads_safe(kb_d["indexing_config_json"], {})
        emb_cfg = embedding.resolve(conn, kb_d["embedding_model_id"])
        parent = conn.execute("SELECT * FROM chunks WHERE id=? AND doc_id=? AND chunk_type='text'",
                              (chunk_id, doc_id)).fetchone()
        passages = chunker.search_passages(text_for_index, json.loads(kb_d["chunking_config_json"])) if parent else []

    vector_enabled = bool(indexing_cfg.get("vector_enabled", True))
    keyword_enabled = bool(indexing_cfg.get("keyword_enabled", True))
    tok = db.tokenize_for_fts(text_for_index) if keyword_enabled else ""

    emb_blob = None
    emb_dim = 0
    vectors = None
    if vector_enabled and emb_cfg:
        vectors = model_client.embed_texts_sync(emb_cfg, [text_for_index, *passages])
        if len(vectors) > 0:
            vec = np.asarray(vectors[0], dtype=np.float32)
            emb_blob = vec.tobytes()
            emb_dim = int(vec.shape[0])

    with db.db_session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if parent and not conn.execute("SELECT 1 FROM chunks WHERE id=? AND content=?", (chunk_id, text_for_index)).fetchone():
            return
        if emb_dim:
            embedding.bind_for_write(conn, kb_id, emb_cfg, emb_dim)
        if parent:
            if parent["chunk_index"] < 3:
                document_scope.refresh(conn, doc_id)
            for i, text in enumerate(passages, 1):
                child_id = str(uuid.uuid4())
                now = db.utc_now()
                tokens = db.tokenize_for_fts(text) if keyword_enabled else ""
                conn.execute("""INSERT INTO chunks(id,kb_id,doc_id,chunk_index,chunk_type,parent_chunk_id,
                    content,tokenized_content,embedding,embedding_dim,created_at,updated_at)
                    VALUES(?,?,?,?,'child',?,?,?,?,?,?,?)""", (child_id, kb_id, doc_id, parent["chunk_index"],
                    chunk_id, text, tokens, vectors[i].tobytes() if emb_dim else None, emb_dim, now, now))
                if tokens:
                    db.sync_chunk_fts(conn, child_id, kb_id, doc_id, tokens)
        conn.execute(
            "UPDATE chunks SET tokenized_content = ?, embedding = ?, embedding_dim = ?, updated_at = ? WHERE id = ?",
            (tok, emb_blob, emb_dim, db.utc_now(), chunk_id),
        )
        if tok:
            db.sync_chunk_fts(conn, chunk_id, kb_id, doc_id, tok)
        else:
            db.delete_chunk_fts(conn, chunk_id)


def enqueue_document(doc_id: str) -> None:
    """Submit a document parsing & indexing job to the background thread pool."""
    _update_doc_status(doc_id, "queued", "已加入解析队列", "")
    _EXECUTOR.submit(process_document_sync, doc_id)


def enqueue_kb_reindex(kb_id: str) -> int:
    """Queue a single atomic rebuild. Ordinary document parsing is separate."""
    with db.db_session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM knowledge_bases WHERE id=? AND index_status='running'", (kb_id,)).fetchone():
            raise ValueError("该库正在重建索引。")
        if conn.execute("SELECT 1 FROM documents WHERE kb_id=? AND parse_status NOT IN ('completed','failed')", (kb_id,)).fetchone():
            raise ValueError("有文档正在处理，请完成后再重建。")
        count = conn.execute("SELECT COUNT(*) FROM documents WHERE kb_id=?", (kb_id,)).fetchone()[0]
        conn.execute("UPDATE knowledge_bases SET index_status='running',index_error='' WHERE id=?", (kb_id,))
    _EXECUTOR.submit(reindex.run_job, kb_id)
    return count


def mark_interrupted_jobs_failed() -> None:
    """On server startup, recover any documents left in transient parsing states."""
    with db.db_session() as conn:
        conn.execute("UPDATE knowledge_bases SET index_status='failed',index_error='服务重启，已保留原索引。' WHERE index_status='running'")
        conn.execute(
            """
            UPDATE documents
            SET parse_status = 'failed',
                progress_stage = '解析中断',
                error_message = '服务重启导致解析中断，请点击重新解析',
                updated_at = ?
            WHERE parse_status IN ('queued', 'parsing', 'ocr', 'chunking', 'question_gen', 'embedding')
            """,
            (db.utc_now(),),
        )
