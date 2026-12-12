"""SQLite-native Knowledge Graph extraction, CRUD, and 1-hop GraphRAG retrieval."""
from __future__ import annotations

import json
import re
import uuid
from typing import Any

from .. import db
from . import model_client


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


def _parse_graph_json(raw: str) -> dict[str, Any]:
    cleaned = raw.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        return {"nodes": [], "relations": []}
    try:
        obj = json.loads(cleaned[start : end + 1])
        if isinstance(obj, dict):
            return {
                "nodes": obj.get("nodes") if isinstance(obj.get("nodes"), list) else [],
                "relations": obj.get("relations") if isinstance(obj.get("relations"), list) else [],
            }
    except Exception:
        pass
    return {"nodes": [], "relations": []}


def _upsert_graph_batch(
    conn,
    kb_id: str,
    doc_id: str,
    chunk_ids: list[str],
    nodes: list[dict[str, Any]],
    relations: list[dict[str, Any]],
) -> tuple[int, int]:
    now = db.utc_now()
    name_to_id: dict[str, str] = {}
    for row in conn.execute("SELECT id, name FROM graph_entities WHERE kb_id = ?", (kb_id,)).fetchall():
        name_to_id[row["name"].strip()] = row["id"]

    entity_cnt = 0
    for node in nodes:
        if not isinstance(node, dict):
            continue
        name = str(node.get("name") or "").strip()
        if not name or len(name) > 120:
            continue
        etype = str(node.get("type") or node.get("entity_type") or "概念").strip()[:64]
        desc = str(node.get("description") or "").strip()[:2000]
        attrs = node.get("attributes") if isinstance(node.get("attributes"), dict) else {}

        existing_id = name_to_id.get(name)
        if existing_id:
            cur = dict(conn.execute("SELECT * FROM graph_entities WHERE id = ?", (existing_id,)).fetchone())
            old_docs = set(db.json_loads_safe(cur["source_doc_ids_json"], []))
            old_chunks = set(db.json_loads_safe(cur["source_chunk_ids_json"], []))
            old_attrs = db.json_loads_safe(cur["attributes_json"], {})
            old_docs.add(doc_id)
            old_chunks.update(chunk_ids)
            old_attrs.update(attrs)
            merged_desc = cur["description"] if len(cur["description"]) >= len(desc) else desc
            conn.execute(
                """
                UPDATE graph_entities
                SET entity_type = ?, description = ?, attributes_json = ?,
                    source_doc_ids_json = ?, source_chunk_ids_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    etype or cur["entity_type"],
                    merged_desc,
                    json.dumps(old_attrs, ensure_ascii=False),
                    json.dumps(sorted(old_docs)),
                    json.dumps(sorted(old_chunks)),
                    now,
                    existing_id,
                ),
            )
        else:
            eid = str(uuid.uuid4())
            name_to_id[name] = eid
            entity_cnt += 1
            conn.execute(
                """
                INSERT INTO graph_entities (
                    id, kb_id, name, entity_type, description, attributes_json,
                    source_doc_ids_json, source_chunk_ids_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    eid,
                    kb_id,
                    name,
                    etype,
                    desc,
                    json.dumps(attrs, ensure_ascii=False),
                    json.dumps([doc_id]),
                    json.dumps(chunk_ids),
                    now,
                    now,
                ),
            )

    rel_cnt = 0
    for rel in relations:
        if not isinstance(rel, dict):
            continue
        src_name = str(rel.get("source") or rel.get("node1") or "").strip()
        tgt_name = str(rel.get("target") or rel.get("node2") or "").strip()
        rtype = str(rel.get("type") or rel.get("relation_type") or "相关").strip()[:64]
        rdesc = str(rel.get("description") or "").strip()[:500]
        if not src_name or not tgt_name or src_name == tgt_name:
            continue

        # Auto-create missing endpoint entities if LLM referenced them directly in relations
        for ep in (src_name, tgt_name):
            if ep not in name_to_id:
                eid = str(uuid.uuid4())
                name_to_id[ep] = eid
                entity_cnt += 1
                conn.execute(
                    """
                    INSERT INTO graph_entities (
                        id, kb_id, name, entity_type, description, attributes_json,
                        source_doc_ids_json, source_chunk_ids_json, created_at, updated_at
                    ) VALUES (?, ?, ?, '概念', '', '{}', ?, ?, ?, ?)
                    """,
                    (eid, kb_id, ep, json.dumps([doc_id]), json.dumps(chunk_ids), now, now),
                )

        sid = name_to_id[src_name]
        tid = name_to_id[tgt_name]
        dup = conn.execute(
            "SELECT id, source_chunk_ids_json FROM graph_relations WHERE kb_id = ? AND source_entity_id = ? AND target_entity_id = ? AND relation_type = ?",
            (kb_id, sid, tid, rtype),
        ).fetchone()
        if dup:
            old_chunks = set(db.json_loads_safe(dup["source_chunk_ids_json"], []))
            old_chunks.update(chunk_ids)
            conn.execute(
                "UPDATE graph_relations SET source_chunk_ids_json = ? WHERE id = ?",
                (json.dumps(sorted(old_chunks)), dup["id"]),
            )
        else:
            rel_cnt += 1
            conn.execute(
                """
                INSERT INTO graph_relations (
                    id, kb_id, source_entity_id, target_entity_id, relation_type,
                    description, weight, source_chunk_ids_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 1.0, ?, ?)
                """,
                (str(uuid.uuid4()), kb_id, sid, tid, rtype, rdesc, json.dumps(chunk_ids), now),
            )
    return entity_cnt, rel_cnt


def extract_graph_for_doc_sync(kb_id: str, doc_id: str) -> dict[str, int]:
    """Extract entities and relations for one document using Chat LLM + extract_config."""
    with db.db_session() as conn:
        kb = conn.execute("SELECT * FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone()
        if not kb:
            return {"entities": 0, "relations": 0}
        chat_cfg = _get_model_cfg(conn, kb["chat_model_id"], "chat")
        if not chat_cfg:
            raise ValueError("请先在「模型设置」中配置对话模型（Chat LLM）再抽取知识图谱。")
        extract_cfg = db.json_loads_safe(kb["extract_config_json"], {})
        chunks = conn.execute(
            "SELECT id, content FROM chunks WHERE doc_id = ? AND chunk_type = 'text' AND enable_status = 'enabled' ORDER BY chunk_index ASC",
            (doc_id,),
        ).fetchall()

    if not chunks:
        return {"entities": 0, "relations": 0}

    allowed_tags = extract_cfg.get("tags") or ["包含", "属于", "适用于", "前置步骤", "依据"]
    example_block = ""
    if extract_cfg.get("text"):
        example_block = f"\n参考示例文本：{extract_cfg['text']}\n参考示例实体：{json.dumps(extract_cfg.get('nodes', []), ensure_ascii=False)}\n参考示例关系：{json.dumps(extract_cfg.get('relations', []), ensure_ascii=False)}\n"

    # Group chunks into ~2400-char batches (max 8 batches/doc)
    batches: list[list[dict]] = []
    cur_batch: list[dict] = []
    cur_len = 0
    for c in chunks:
        if cur_batch and cur_len + len(c["content"]) > 2400:
            batches.append(cur_batch)
            cur_batch = []
            cur_len = 0
        cur_batch.append({"id": c["id"], "content": c["content"]})
        cur_len += len(c["content"])
        if len(batches) >= 8:
            break
    if cur_batch and len(batches) < 8:
        batches.append(cur_batch)

    total_e = 0
    total_r = 0
    for batch in batches:
        batch_text = "\n\n".join(b["content"] for b in batch)
        chunk_ids = [b["id"] for b in batch]
        prompt = (
            "你是高校党建知识图谱抽取助手。请从下方文本中抽取核心实体（人物、组织、制度、流程阶段、文件、条件等）及实体间的明确关系。\n"
            f"优先使用以下关系类型：{', '.join(allowed_tags)}。\n"
            f"{example_block}"
            "严格输出单个 JSON 对象，不要包含额外文字：\n"
            '{"nodes":[{"name":"实体名","type":"实体类型","description":"一句话描述"}],"relations":[{"source":"实体A","type":"关系类型","target":"实体B","description":"关系说明"}]}\n\n'
            f"待抽取文本：\n{batch_text[:3000]}"
        )
        raw = model_client.chat_completion_sync(
            chat_cfg,
            [{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=1500,
            timeout=60.0,
        )
        parsed = _parse_graph_json(raw)
        with db.db_session() as conn:
            de, dr = _upsert_graph_batch(conn, kb_id, doc_id, chunk_ids, parsed["nodes"], parsed["relations"])
            total_e += de
            total_r += dr

    return {"entities": total_e, "relations": total_r}


def list_graph(kb_id: str, q: str = "", relation_type: str = "") -> dict:
    with db.db_session() as conn:
        entities = [dict(r) for r in conn.execute("SELECT * FROM graph_entities WHERE kb_id = ? ORDER BY updated_at DESC", (kb_id,)).fetchall()]
        relations = [dict(r) for r in conn.execute("SELECT * FROM graph_relations WHERE kb_id = ?", (kb_id,)).fetchall()]

    if relation_type.strip():
        relations = [r for r in relations if r["relation_type"] == relation_type.strip()]

    degree: dict[str, int] = {e["id"]: 0 for e in entities}
    for r in relations:
        degree[r["source_entity_id"]] = degree.get(r["source_entity_id"], 0) + 1
        degree[r["target_entity_id"]] = degree.get(r["target_entity_id"], 0) + 1

    if q.strip():
        ql = q.strip().lower()
        matched_ids = {e["id"] for e in entities if ql in e["name"].lower() or ql in e["description"].lower() or ql in e["entity_type"].lower()}
        # Include 1-hop neighbors of matched nodes
        neighbor_ids = set(matched_ids)
        for r in relations:
            if r["source_entity_id"] in matched_ids:
                neighbor_ids.add(r["target_entity_id"])
            if r["target_entity_id"] in matched_ids:
                neighbor_ids.add(r["source_entity_id"])
        entities = [e for e in entities if e["id"] in neighbor_ids]
        relations = [r for r in relations if r["source_entity_id"] in neighbor_ids and r["target_entity_id"] in neighbor_ids]

    rel_types = sorted({r["relation_type"] for r in relations})
    nodes = [
        {
            "id": e["id"],
            "name": e["name"],
            "title": e["name"],
            "entity_type": e["entity_type"],
            "group": e["entity_type"],
            "description": e["description"],
            "attributes": db.json_loads_safe(e["attributes_json"], {}),
            "source_doc_ids": db.json_loads_safe(e["source_doc_ids_json"], []),
            "source_chunk_ids": db.json_loads_safe(e["source_chunk_ids_json"], []),
            "degree": degree.get(e["id"], 0),
        }
        for e in entities
    ]
    edges = [
        {
            "id": r["id"],
            "source": r["source_entity_id"],
            "target": r["target_entity_id"],
            "label": r["relation_type"],
            "relation_type": r["relation_type"],
            "description": r["description"],
        }
        for r in relations
    ]
    return {"nodes": nodes, "edges": edges, "relation_types": rel_types}


def get_entity_detail(entity_id: str) -> dict | None:
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM graph_entities WHERE id = ?", (entity_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        chunk_ids = db.json_loads_safe(d["source_chunk_ids_json"], [])
        chunks = []
        if chunk_ids:
            ph = ",".join("?" for _ in chunk_ids[:20])
            crows = conn.execute(
                f"""
                SELECT c.id, c.doc_id, d.title AS doc_title, c.page_no, c.content
                FROM chunks c JOIN documents d ON d.id = c.doc_id
                WHERE c.id IN ({ph})
                """,
                chunk_ids[:20],
            ).fetchall()
            chunks = [dict(c) for c in crows]
        rels = conn.execute(
            """
            SELECT r.*, e1.name AS source_name, e2.name AS target_name
            FROM graph_relations r
            JOIN graph_entities e1 ON e1.id = r.source_entity_id
            JOIN graph_entities e2 ON e2.id = r.target_entity_id
            WHERE r.source_entity_id = ? OR r.target_entity_id = ?
            """,
            (entity_id, entity_id),
        ).fetchall()
        return {
            "id": d["id"],
            "kb_id": d["kb_id"],
            "name": d["name"],
            "entity_type": d["entity_type"],
            "description": d["description"],
            "attributes": db.json_loads_safe(d["attributes_json"], {}),
            "source_chunks": chunks,
            "relations": [dict(r) for r in rels],
        }


def create_entity(kb_id: str, name: str, entity_type: str, description: str, attributes: dict) -> dict:
    eid = str(uuid.uuid4())
    now = db.utc_now()
    with db.db_session() as conn:
        if conn.execute("SELECT id FROM graph_entities WHERE kb_id = ? AND name = ?", (kb_id, name.strip())).fetchone():
            raise ValueError(f"实体“{name.strip()}”已存在。")
        conn.execute(
            """
            INSERT INTO graph_entities (id, kb_id, name, entity_type, description, attributes_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (eid, kb_id, name.strip(), entity_type.strip() or "概念", description.strip(), json.dumps(attributes, ensure_ascii=False), now, now),
        )
    return get_entity_detail(eid)  # type: ignore[return-value]


def update_entity(entity_id: str, name: str | None, entity_type: str | None, description: str | None, attributes: dict | None) -> dict | None:
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM graph_entities WHERE id = ?", (entity_id,)).fetchone()
        if not row:
            return None
        cur = dict(row)
        conn.execute(
            "UPDATE graph_entities SET name = ?, entity_type = ?, description = ?, attributes_json = ?, updated_at = ? WHERE id = ?",
            (
                name.strip() if name is not None else cur["name"],
                entity_type.strip() if entity_type is not None else cur["entity_type"],
                description.strip() if description is not None else cur["description"],
                json.dumps(attributes, ensure_ascii=False) if attributes is not None else cur["attributes_json"],
                db.utc_now(),
                entity_id,
            ),
        )
    return get_entity_detail(entity_id)


def delete_entity(entity_id: str) -> bool:
    with db.db_session() as conn:
        cur = conn.execute("DELETE FROM graph_entities WHERE id = ?", (entity_id,))
        return cur.rowcount > 0


def create_relation(kb_id: str, source_id: str, target_id: str, relation_type: str, description: str) -> dict:
    if source_id == target_id:
        raise ValueError("源实体与目标实体不能相同。")
    rid = str(uuid.uuid4())
    now = db.utc_now()
    with db.db_session() as conn:
        conn.execute(
            """
            INSERT INTO graph_relations (id, kb_id, source_entity_id, target_entity_id, relation_type, description, weight, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 1.0, ?)
            """,
            (rid, kb_id, source_id, target_id, relation_type.strip(), description.strip(), now),
        )
        return dict(conn.execute("SELECT * FROM graph_relations WHERE id = ?", (rid,)).fetchone())


def delete_relation(relation_id: str) -> bool:
    with db.db_session() as conn:
        cur = conn.execute("DELETE FROM graph_relations WHERE id = ?", (relation_id,))
        return cur.rowcount > 0


def search_graph_chunk_ids(kb_ids: list[str], query: str, limit: int | None = 10) -> list[tuple[str, str]]:
    """Find chunks connected to entities matching the query (plus 1-hop graph neighbors)."""
    if not kb_ids or not query.strip():
        return []
    tokens = [t for t in db.tokenize_for_fts(query).split() if len(t) >= 2]
    if not tokens:
        return []
    ph = ",".join("?" for _ in kb_ids)
    with db.read_session() as conn:
        entities = [dict(r) for r in conn.execute(f"SELECT * FROM graph_entities WHERE kb_id IN ({ph})", kb_ids).fetchall()]
        if not entities:
            return []
        relations = [dict(r) for r in conn.execute(f"SELECT * FROM graph_relations WHERE kb_id IN ({ph})", kb_ids).fetchall()]

    by_id = {e["id"]: e for e in entities}
    matched_entities: list[tuple[int, dict]] = []
    q_lower = query.lower()
    for e in entities:
        name_l = e["name"].lower()
        score = 0
        if name_l in q_lower or q_lower in name_l:
            score += 5
        for t in tokens:
            if t in name_l:
                score += 2
            elif t in e["description"].lower():
                score += 1
        if score > 0:
            matched_entities.append((score, e))

    matched_entities.sort(key=lambda x: x[0], reverse=True)
    chunk_hints: dict[str, str] = {}
    for _, ent in matched_entities[:5]:
        for cid in db.json_loads_safe(ent["source_chunk_ids_json"], []):
            chunk_hints.setdefault(cid, f"图谱实体：{ent['name']}")
        for r in relations:
            if r["source_entity_id"] == ent["id"] and r["target_entity_id"] in by_id:
                nb = by_id[r["target_entity_id"]]
                hint = f"图谱关系：{ent['name']} -[{r['relation_type']}]-> {nb['name']}"
                for cid in db.json_loads_safe(r["source_chunk_ids_json"], []) + db.json_loads_safe(nb["source_chunk_ids_json"], []):
                    chunk_hints.setdefault(cid, hint)
            elif r["target_entity_id"] == ent["id"] and r["source_entity_id"] in by_id:
                nb = by_id[r["source_entity_id"]]
                hint = f"图谱关系：{nb['name']} -[{r['relation_type']}]-> {ent['name']}"
                for cid in db.json_loads_safe(r["source_chunk_ids_json"], []) + db.json_loads_safe(nb["source_chunk_ids_json"], []):
                    chunk_hints.setdefault(cid, hint)

    return list(chunk_hints.items())[:limit]
