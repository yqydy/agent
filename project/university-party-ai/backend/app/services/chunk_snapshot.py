"""Keep one reversible snapshot of a document's chunks and edits before reparsing."""
import base64
import json
import zlib

from .. import db


def capture(conn, doc_id: str) -> None:
    rows = [dict(r) for r in conn.execute("SELECT * FROM chunks WHERE doc_id=?", (doc_id,))]
    if not rows:
        return
    for row in rows:
        if row["embedding"]:
            row["embedding"] = base64.b64encode(row["embedding"]).decode("ascii")
    revisions = [dict(r) for r in conn.execute("""
        SELECT r.* FROM chunk_revisions r JOIN chunks c ON c.id=r.chunk_id WHERE c.doc_id=?
    """, (doc_id,))]
    payload = zlib.compress(json.dumps([rows, revisions], ensure_ascii=False).encode())
    conn.execute("""INSERT OR REPLACE INTO chunk_snapshots(doc_id,model_id,payload)
                    SELECT d.id,k.embedding_model_id,? FROM documents d
                    JOIN knowledge_bases k ON k.id=d.kb_id WHERE d.id=?""", (payload, doc_id))


def restore(conn, doc_id: str) -> None:
    row = conn.execute("""SELECT b.payload,b.model_id,d.kb_id,k.embedding_model_id
        FROM chunk_snapshots b JOIN documents d ON d.id=b.doc_id
        JOIN knowledge_bases k ON k.id=d.kb_id WHERE b.doc_id=?""", (doc_id,)).fetchone()
    if not row or row["model_id"] != row["embedding_model_id"]:
        raise ValueError("没有与当前向量模型匹配的分段快照。")
    chunks, revisions = json.loads(zlib.decompress(row["payload"]))
    capture(conn, doc_id)
    db.delete_doc_fts(conn, doc_id)
    conn.execute("DELETE FROM chunks WHERE doc_id=?", (doc_id,))
    for c in chunks:
        if c["embedding"]:
            c["embedding"] = base64.b64decode(c["embedding"])
            db.ensure_vector_index(conn, c["embedding_dim"])
        conn.execute("""INSERT INTO chunks(id,kb_id,doc_id,chunk_index,chunk_type,parent_chunk_id,
            content,tokenized_content,answer_content,similar_questions_json,page_no,section_title,
            source_type,enable_status,embedding,embedding_dim,created_at,updated_at)
            VALUES(:id,:kb_id,:doc_id,:chunk_index,:chunk_type,:parent_chunk_id,:content,:tokenized_content,
            :answer_content,:similar_questions_json,:page_no,:section_title,:source_type,:enable_status,
            :embedding,:embedding_dim,:created_at,:updated_at)""", c)
        if c["tokenized_content"]:
            conn.execute("INSERT INTO chunks_fts(chunk_id,kb_id,doc_id,tokenized_content) VALUES(?,?,?,?)",
                         (c["id"], row["kb_id"], doc_id, c["tokenized_content"]))
    conn.executemany("""INSERT INTO chunk_revisions(id,chunk_id,previous_content,new_content,note,created_at)
                        VALUES(:id,:chunk_id,:previous_content,:new_content,:note,:created_at)""", revisions)
    conn.execute("""UPDATE documents SET chunk_count=?,parse_status='completed',error_message='',
                    progress_stage='已恢复分段快照',updated_at=? WHERE id=?""",
                 (sum(c["chunk_type"] == "text" for c in chunks), db.utc_now(), doc_id))
