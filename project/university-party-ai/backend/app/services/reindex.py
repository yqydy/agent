"""Rebuild derived data from current revisions, without parsing original files."""
from __future__ import annotations

import sqlite3
import uuid

import numpy as np

from .. import db
from . import chunker, embedding, model_client


def _snapshot(conn, kb_id):
    kb = conn.execute("SELECT embedding_model_id,indexing_config_json,chunking_config_json FROM knowledge_bases WHERE id=?",
                      (kb_id,)).fetchone()
    if not kb:
        raise ValueError("知识库不存在。")
    versions = [
        conn.execute(f"SELECT id,updated_at FROM {table} WHERE kb_id=? ORDER BY id", (kb_id,)).fetchall()
        for table in ("chunks", "wiki_pages")
    ]
    return kb, versions


def _stage(conn: sqlite3.Connection, kb_id: str, model, options, chunking) -> int:
    # Only temporary tables are written while waiting for the embedding service.
    conn.execute("""CREATE TEMP TABLE staged(
        id TEXT PRIMARY KEY, doc TEXT, tokens TEXT, vec BLOB, dim INTEGER, parent TEXT, passage TEXT
    )""")
    width = 0
    for wiki, sql in (
        (False, "SELECT id,doc_id,content,chunk_type,similar_questions_json FROM chunks WHERE kb_id=? AND chunk_type!='child'"),
        (True, "SELECT id,title,content FROM wiki_pages WHERE kb_id=?"),
    ):
        use_keywords = options.get("keyword_enabled", True) or (wiki and not options.get("vector_enabled", True))
        cursor = conn.execute(sql, (kb_id,))
        while rows := cursor.fetchmany(64):
            texts, records = [], []
            for row in rows:
                if wiki:
                    text = (row["title"] + "\n" + row["content"]).strip()
                elif row["chunk_type"] == "faq":
                    text = "\n".join([row["content"], *db.json_loads_safe(row["similar_questions_json"], [])])
                else:
                    text = row["content"]
                texts.append(text)
                records.append((row["id"], None if wiki else row["doc_id"], None, None))
                if not wiki and row["chunk_type"] == "text":
                    for passage in chunker.search_passages(text, chunking):
                        texts.append(passage)
                        records.append((str(uuid.uuid4()), row["doc_id"], row["id"], passage))
            vectors = None
            if options.get("vector_enabled", True):
                if not model:
                    raise ValueError("未配置向量模型。")
                vectors = model_client.embed_texts_sync(model, [t[:6000] for t in texts] if wiki else texts)
                if (vectors.ndim != 2 or len(vectors) != len(texts) or not vectors.shape[1]
                        or (width and width != vectors.shape[1]) or not np.isfinite(vectors).all()):
                    raise ValueError("向量数量、维度或数值异常，保留旧索引。")
                width = vectors.shape[1]
            conn.executemany("INSERT INTO staged VALUES(?,?,?,?,?,?,?)", [
                (cid, doc,
                 db.tokenize_for_fts(texts[i]) if use_keywords else "",
                 vectors[i].astype(np.float32, copy=False).tobytes() if vectors is not None else None, width, parent, passage)
                for i, (cid, doc, parent, passage) in enumerate(records)
            ])
    conn.commit()
    return width


def rebuild(kb_id: str) -> None:
    """Publish the entire new index in one transaction, or leave the old one intact."""
    with db.db_session() as conn:
        kb, versions = _snapshot(conn, kb_id)
        model = embedding.resolve(conn, kb["embedding_model_id"])
        width = _stage(conn, kb_id, model, db.json_loads_safe(kb["indexing_config_json"], {}),
                       db.json_loads_safe(kb["chunking_config_json"], {}))
        conn.execute("BEGIN IMMEDIATE")
        if _snapshot(conn, kb_id) != (kb, versions):
            raise ValueError("重建期间有内容或配置变更，已取消本次替换，请重试。")
        if width:
            embedding.bind_for_write(conn, kb_id, model, width, rebuilding=True)
        conn.execute("DELETE FROM chunks WHERE kb_id=? AND chunk_type='child'", (kb_id,))
        for table in ("chunks", "wiki_pages"):
            conn.execute(f"""UPDATE {table} AS t SET (tokenized_content,embedding,embedding_dim) =
                (SELECT tokens,vec,dim FROM staged WHERE id=t.id) WHERE kb_id=?""", (kb_id,))
        now = db.utc_now()
        conn.execute("""INSERT INTO chunks(id,kb_id,doc_id,chunk_index,chunk_type,parent_chunk_id,
                        content,tokenized_content,embedding,embedding_dim,created_at,updated_at)
                        SELECT s.id,c.kb_id,c.doc_id,c.chunk_index,'child',c.id,s.passage,s.tokens,s.vec,s.dim,?,?
                        FROM staged s JOIN chunks c ON c.id=s.parent WHERE s.parent IS NOT NULL""", (now, now))
        db.delete_kb_fts(conn, kb_id)
        db.delete_kb_wiki_fts(conn, kb_id)
        conn.execute("""INSERT INTO chunks_fts(chunk_id,kb_id,doc_id,tokenized_content)
                        SELECT id,?,doc,tokens FROM staged WHERE doc IS NOT NULL AND tokens!=''""", (kb_id,))
        conn.execute("""INSERT INTO wiki_pages_fts(page_id,kb_id,tokenized_content)
                        SELECT id,?,tokens FROM staged WHERE doc IS NULL AND tokens!=''""", (kb_id,))
        conn.execute("UPDATE knowledge_bases SET index_status='completed',index_error='' WHERE id=?", (kb_id,))


def run_job(kb_id: str) -> None:
    try:
        rebuild(kb_id)
    except Exception as exc:
        with db.db_session() as conn:
            conn.execute("UPDATE knowledge_bases SET index_status='failed',index_error=? WHERE id=?",
                         (str(exc)[:300], kb_id))
