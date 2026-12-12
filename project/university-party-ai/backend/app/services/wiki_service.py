"""Wiki system service: folders, pages, [[wikilinks]], revisions/rollback, graph, health issues, AI compile."""
from __future__ import annotations

import difflib
import json
import re
import uuid
from typing import Any

import numpy as np

from .. import db
from . import embedding, model_client

_WIKILINK_BRACKET_RE = re.compile(r"\[\[([^\]|]+?)(?:\|([^\]]+?))?\]\]")
_WIKILINK_MD_RE = re.compile(r"\[[^\]]+\]\(wiki://([^)\s]+)\)")


def normalize_slug(raw: str) -> str:
    s = re.sub(r"[\s/\\]+", "-", (raw or "").strip().lower())
    s = re.sub(r"[^\w\u4e00-\u9fff-]", "", s)
    return s.strip("-") or f"page-{uuid.uuid4().hex[:8]}"


def extract_wikilinks(content: str) -> list[str]:
    """Extract unique target titles/slugs from [[Title]] and [Text](wiki://slug) syntax."""
    targets: list[str] = []
    seen: set[str] = set()
    for m in _WIKILINK_BRACKET_RE.finditer(content or ""):
        t = m.group(1).strip()
        if t and t not in seen:
            seen.add(t)
            targets.append(t)
    for m in _WIKILINK_MD_RE.finditer(content or ""):
        t = m.group(1).strip()
        if t and t not in seen:
            seen.add(t)
            targets.append(t)
    return targets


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


def _prune_revisions(conn, page_id: str) -> None:
    """Enforce 2-tier revision retention: soft cap 50 (auto first), hard cap 200."""
    rows = conn.execute(
        "SELECT id, source FROM wiki_page_revisions WHERE page_id = ? ORDER BY version DESC",
        (page_id,),
    ).fetchall()
    if len(rows) <= 50:
        return
    # Soft prune automated snapshots beyond 50 while keeping manual/rollback edits up to 200
    to_delete: list[str] = []
    kept = 0
    for idx, r in enumerate(rows):
        if idx < 50:
            kept += 1
            continue
        if r["source"] != "manual" and kept >= 50:
            to_delete.append(r["id"])
        elif kept < 200:
            kept += 1
        else:
            to_delete.append(r["id"])
    for rid in to_delete:
        conn.execute("DELETE FROM wiki_page_revisions WHERE id = ?", (rid,))


def _index_wiki_page_sync(kb_id: str, page_id: str, title: str, content: str) -> None:
    text = f"{title}\n{content}".strip()
    with db.db_session() as conn:
        kb = conn.execute("SELECT embedding_model_id,indexing_config_json FROM knowledge_bases WHERE id=?", (kb_id,)).fetchone()
        if not kb:
            return
        options = db.json_loads_safe(kb["indexing_config_json"], {})
        tok = db.tokenize_for_fts(text) if options.get("keyword_enabled", True) or not options.get("vector_enabled", True) else ""
        emb_cfg = embedding.resolve(conn, kb["embedding_model_id"]) if options.get("vector_enabled", True) else None

    emb_blob = None
    emb_dim = 0
    if emb_cfg and text:
        try:
            vecs = model_client.embed_texts_sync(emb_cfg, [text[:6000]])
            if len(vecs) > 0:
                vec = np.asarray(vecs[0], dtype=np.float32)
                emb_blob = vec.tobytes()
                emb_dim = int(vec.shape[0])
        except Exception:
            emb_blob = None
            emb_dim = 0

    with db.db_session() as conn:
        if emb_dim:
            embedding.bind_for_write(conn, kb_id, emb_cfg, emb_dim)
        conn.execute(
            "UPDATE wiki_pages SET tokenized_content = ?, embedding = ?, embedding_dim = ? WHERE id = ?",
            (tok, emb_blob, emb_dim, page_id),
        )
        db.sync_wiki_fts(conn, page_id, kb_id, tok)


def _record_revision(
    conn,
    page_id: str,
    title: str,
    content: str,
    source: str = "manual",
    note: str = "",
) -> None:
    max_ver = conn.execute(
        "SELECT COALESCE(MAX(version), 0) FROM wiki_page_revisions WHERE page_id = ?",
        (page_id,),
    ).fetchone()[0]
    conn.execute(
        """
        INSERT INTO wiki_page_revisions (id, page_id, version, title, content, source, note, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (str(uuid.uuid4()), page_id, int(max_ver) + 1, title, content, source, note, db.utc_now()),
    )
    _prune_revisions(conn, page_id)


def list_folders(kb_id: str) -> list[dict]:
    with db.db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM wiki_folders WHERE kb_id = ? ORDER BY sort_order ASC, created_at ASC",
            (kb_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def create_folder(kb_id: str, name: str, parent_id: str = "", sort_order: int = 0) -> dict:
    fid = str(uuid.uuid4())
    now = db.utc_now()
    with db.db_session() as conn:
        conn.execute(
            "INSERT INTO wiki_folders (id, kb_id, parent_id, name, sort_order, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (fid, kb_id, parent_id, name.strip(), sort_order, now, now),
        )
        return dict(conn.execute("SELECT * FROM wiki_folders WHERE id = ?", (fid,)).fetchone())


def update_folder(folder_id: str, name: str | None = None, parent_id: str | None = None, sort_order: int | None = None) -> dict | None:
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM wiki_folders WHERE id = ?", (folder_id,)).fetchone()
        if not row:
            return None
        cur = dict(row)
        conn.execute(
            "UPDATE wiki_folders SET name = ?, parent_id = ?, sort_order = ?, updated_at = ? WHERE id = ?",
            (
                name.strip() if name is not None else cur["name"],
                parent_id if parent_id is not None else cur["parent_id"],
                sort_order if sort_order is not None else cur["sort_order"],
                db.utc_now(),
                folder_id,
            ),
        )
        return dict(conn.execute("SELECT * FROM wiki_folders WHERE id = ?", (folder_id,)).fetchone())


def delete_folder(folder_id: str) -> bool:
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM wiki_folders WHERE id = ?", (folder_id,)).fetchone()
        if not row:
            return False
        conn.execute("UPDATE wiki_pages SET folder_id = '' WHERE folder_id = ?", (folder_id,))
        conn.execute("UPDATE wiki_folders SET parent_id = ? WHERE parent_id = ?", (row["parent_id"], folder_id))
        conn.execute("DELETE FROM wiki_folders WHERE id = ?", (folder_id,))
        return True


def _serialize_page_summary(row) -> dict:
    d = dict(row)
    return {
        "id": d["id"],
        "kb_id": d["kb_id"],
        "folder_id": d["folder_id"],
        "slug": d["slug"],
        "title": d["title"],
        "summary": d["summary"],
        "source_doc_ids": db.json_loads_safe(d["source_doc_ids_json"], []),
        "out_links": db.json_loads_safe(d["out_links_json"], []),
        "is_pinned": bool(d["is_pinned"]),
        "status": d["status"],
        "created_at": d["created_at"],
        "updated_at": d["updated_at"],
    }


def list_pages(kb_id: str, q: str = "", folder_id: str | None = None) -> list[dict]:
    with db.db_session() as conn:
        sql = "SELECT * FROM wiki_pages WHERE kb_id = ?"
        params: list[Any] = [kb_id]
        if folder_id is not None and folder_id != "__all__":
            sql += " AND folder_id = ?"
            params.append(folder_id)
        if q.strip():
            sql += " AND (title LIKE ? OR content LIKE ?)"
            like = f"%{q.strip()}%"
            params.extend([like, like])
        sql += " ORDER BY is_pinned DESC, updated_at DESC"
        rows = conn.execute(sql, params).fetchall()
        return [_serialize_page_summary(r) for r in rows]


def get_page(page_id: str) -> dict | None:
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM wiki_pages WHERE id = ?", (page_id,)).fetchone()
        if not row:
            return None
        d = _serialize_page_summary(row)
        d["content"] = row["content"]

        # Resolve backlinks & outlink targets across KB
        all_pages = conn.execute(
            "SELECT id, slug, title, out_links_json FROM wiki_pages WHERE kb_id = ?",
            (row["kb_id"],),
        ).fetchall()
        by_key: dict[str, dict] = {}
        for p in all_pages:
            by_key[p["slug"].lower()] = {"id": p["id"], "slug": p["slug"], "title": p["title"]}
            by_key[p["title"].strip().lower()] = {"id": p["id"], "slug": p["slug"], "title": p["title"]}

        my_keys = {row["slug"].lower(), row["title"].strip().lower()}
        backlinks = []
        for p in all_pages:
            if p["id"] == page_id:
                continue
            links = db.json_loads_safe(p["out_links_json"], [])
            if any(lk.strip().lower() in my_keys for lk in links):
                backlinks.append({"id": p["id"], "slug": p["slug"], "title": p["title"]})

        outlink_targets = []
        for lk in d["out_links"]:
            target = by_key.get(lk.strip().lower())
            outlink_targets.append({"label": lk, "target": target, "broken": target is None})

        d["backlinks"] = backlinks
        d["outlink_targets"] = outlink_targets
        return d


def create_page(
    kb_id: str,
    title: str,
    content: str = "",
    slug: str = "",
    folder_id: str = "",
    summary: str = "",
    source_doc_ids: list[str] | None = None,
    is_pinned: bool = False,
    status: str = "published",
    source: str = "manual",
    note: str = "创建页面",
) -> dict:
    pid = str(uuid.uuid4())
    now = db.utc_now()
    base_slug = normalize_slug(slug or title)
    out_links = extract_wikilinks(content)
    src_docs = source_doc_ids or []

    with db.db_session() as conn:
        final_slug = base_slug
        suffix = 1
        while conn.execute("SELECT id FROM wiki_pages WHERE kb_id = ? AND slug = ?", (kb_id, final_slug)).fetchone():
            suffix += 1
            final_slug = f"{base_slug}-{suffix}"

        conn.execute(
            """
            INSERT INTO wiki_pages (
                id, kb_id, folder_id, slug, title, content, summary,
                source_doc_ids_json, out_links_json, is_pinned, status,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pid,
                kb_id,
                folder_id,
                final_slug,
                title.strip(),
                content,
                summary.strip(),
                json.dumps(src_docs, ensure_ascii=False),
                json.dumps(out_links, ensure_ascii=False),
                1 if is_pinned else 0,
                status,
                now,
                now,
            ),
        )
        _record_revision(conn, pid, title.strip(), content, source=source, note=note)

    _index_wiki_page_sync(kb_id, pid, title.strip(), content)
    return get_page(pid)  # type: ignore[return-value]


def update_page(
    page_id: str,
    title: str | None = None,
    slug: str | None = None,
    folder_id: str | None = None,
    content: str | None = None,
    summary: str | None = None,
    source_doc_ids: list[str] | None = None,
    is_pinned: bool | None = None,
    status: str | None = None,
    source: str = "manual",
    note: str = "",
) -> dict | None:
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM wiki_pages WHERE id = ?", (page_id,)).fetchone()
        if not row:
            return None
        cur = dict(row)
        new_title = title.strip() if title is not None else cur["title"]
        new_slug = normalize_slug(slug) if (slug is not None and slug.strip()) else cur["slug"]
        if new_slug != cur["slug"]:
            if conn.execute("SELECT id FROM wiki_pages WHERE kb_id = ? AND slug = ? AND id != ?", (cur["kb_id"], new_slug, page_id)).fetchone():
                new_slug = f"{new_slug}-{uuid.uuid4().hex[:4]}"
        new_folder = folder_id if folder_id is not None else cur["folder_id"]
        new_content = content if content is not None else cur["content"]
        new_summary = summary.strip() if summary is not None else cur["summary"]
        new_src_docs = json.dumps(source_doc_ids, ensure_ascii=False) if source_doc_ids is not None else cur["source_doc_ids_json"]
        new_pin = (1 if is_pinned else 0) if is_pinned is not None else cur["is_pinned"]
        new_status = status if status is not None else cur["status"]
        new_links = json.dumps(extract_wikilinks(new_content), ensure_ascii=False)
        now = db.utc_now()

        conn.execute(
            """
            UPDATE wiki_pages
            SET title = ?, slug = ?, folder_id = ?, content = ?, summary = ?,
                source_doc_ids_json = ?, out_links_json = ?, is_pinned = ?, status = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_title, new_slug, new_folder, new_content, new_summary, new_src_docs, new_links, new_pin, new_status, now, page_id),
        )
        if new_content != cur["content"] or new_title != cur["title"]:
            _record_revision(conn, page_id, new_title, new_content, source=source, note=note)
        kb_id = cur["kb_id"]

    if content is not None or title is not None:
        _index_wiki_page_sync(kb_id, page_id, new_title, new_content)
    return get_page(page_id)


def delete_page(page_id: str) -> bool:
    with db.db_session() as conn:
        if not conn.execute("SELECT id FROM wiki_pages WHERE id = ?", (page_id,)).fetchone():
            return False
        db.delete_wiki_fts(conn, page_id)
        conn.execute("DELETE FROM wiki_pages WHERE id = ?", (page_id,))
        return True


def list_revisions(page_id: str) -> list[dict]:
    with db.db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM wiki_page_revisions WHERE page_id = ? ORDER BY version DESC",
            (page_id,),
        ).fetchall()
        items = [dict(r) for r in rows]
        for idx, item in enumerate(items):
            prev = items[idx + 1]["content"] if idx + 1 < len(items) else ""
            diff_lines = list(
                difflib.unified_diff(
                    prev.splitlines(),
                    item["content"].splitlines(),
                    fromfile=f"v{item['version'] - 1}" if idx + 1 < len(items) else "empty",
                    tofile=f"v{item['version']}",
                    lineterm="",
                )
            )
            item["diff"] = "\n".join(diff_lines[:120])
        return items


def rollback_page(page_id: str, revision_id: str) -> dict | None:
    with db.db_session() as conn:
        rev = conn.execute(
            "SELECT * FROM wiki_page_revisions WHERE id = ? AND page_id = ?",
            (revision_id, page_id),
        ).fetchone()
        if not rev:
            return None
        ver = rev["version"]
        rev_title = rev["title"]
        rev_content = rev["content"]
    return update_page(
        page_id,
        title=rev_title,
        content=rev_content,
        source="rollback",
        note=f"回滚至版本 v{ver}",
    )


def get_wiki_graph(kb_id: str) -> dict:
    with db.db_session() as conn:
        folders = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM wiki_folders WHERE kb_id = ?", (kb_id,)).fetchall()}
        pages = conn.execute("SELECT id, slug, title, folder_id, out_links_json, is_pinned, status FROM wiki_pages WHERE kb_id = ?", (kb_id,)).fetchall()

    by_key: dict[str, str] = {}
    for p in pages:
        by_key[p["slug"].lower()] = p["id"]
        by_key[p["title"].strip().lower()] = p["id"]

    degree: dict[str, int] = {p["id"]: 0 for p in pages}
    edges: list[dict] = []
    seen_edges: set[tuple[str, str]] = set()

    for p in pages:
        links = db.json_loads_safe(p["out_links_json"], [])
        for lk in links:
            target_id = by_key.get(lk.strip().lower())
            if target_id and target_id != p["id"]:
                key = (p["id"], target_id)
                if key not in seen_edges:
                    seen_edges.add(key)
                    edges.append({"source": p["id"], "target": target_id, "label": lk, "broken": False})
                    degree[p["id"]] = degree.get(p["id"], 0) + 1
                    degree[target_id] = degree.get(target_id, 0) + 1

    nodes = [
        {
            "id": p["id"],
            "slug": p["slug"],
            "title": p["title"],
            "folder_id": p["folder_id"],
            "group": folders.get(p["folder_id"], "未分组"),
            "degree": degree.get(p["id"], 0),
            "is_pinned": bool(p["is_pinned"]),
            "status": p["status"],
        }
        for p in pages
    ]
    return {"nodes": nodes, "edges": edges}


def scan_wiki_issues(kb_id: str) -> list[dict]:
    """Scan all Wiki pages for broken links, orphan pages, empty content, and outdated source docs."""
    now = db.utc_now()
    with db.db_session() as conn:
        pages = conn.execute("SELECT * FROM wiki_pages WHERE kb_id = ?", (kb_id,)).fetchall()
        docs = {r["id"]: dict(r) for r in conn.execute("SELECT id, title, updated_at FROM documents WHERE kb_id = ?", (kb_id,)).fetchall()}
        conn.execute("DELETE FROM wiki_page_issues WHERE kb_id = ?", (kb_id,))

        by_key: dict[str, str] = {}
        for p in pages:
            by_key[p["slug"].lower()] = p["id"]
            by_key[p["title"].strip().lower()] = p["id"]

        in_degree: dict[str, int] = {p["id"]: 0 for p in pages}
        out_degree: dict[str, int] = {p["id"]: 0 for p in pages}
        issues: list[dict] = []

        for p in pages:
            links = db.json_loads_safe(p["out_links_json"], [])
            for lk in links:
                tid = by_key.get(lk.strip().lower())
                if tid and tid != p["id"]:
                    out_degree[p["id"]] += 1
                    in_degree[tid] += 1
                elif not tid:
                    issues.append(
                        {
                            "id": str(uuid.uuid4()),
                            "kb_id": kb_id,
                            "page_id": p["id"],
                            "page_title": p["title"],
                            "issue_type": "broken_link",
                            "target_slug": lk,
                            "detail": f"页面《{p['title']}》引用了不存在的目标 [[{lk}]]",
                            "status": "open",
                            "created_at": now,
                        }
                    )

            if len((p["content"] or "").strip()) < 30:
                issues.append(
                    {
                        "id": str(uuid.uuid4()),
                        "kb_id": kb_id,
                        "page_id": p["id"],
                        "page_title": p["title"],
                        "issue_type": "empty_content",
                        "target_slug": "",
                        "detail": f"页面《{p['title']}》正文过短（不足 30 字），建议补充内容",
                        "status": "open",
                        "created_at": now,
                    }
                )

            for did in db.json_loads_safe(p["source_doc_ids_json"], []):
                doc = docs.get(did)
                if not doc:
                    issues.append(
                        {
                            "id": str(uuid.uuid4()),
                            "kb_id": kb_id,
                            "page_id": p["id"],
                            "page_title": p["title"],
                            "issue_type": "source_outdated",
                            "target_slug": did,
                            "detail": f"页面《{p['title']}》绑定的来源文档已被删除",
                            "status": "open",
                            "created_at": now,
                        }
                    )
                elif doc["updated_at"] > p["updated_at"]:
                    issues.append(
                        {
                            "id": str(uuid.uuid4()),
                            "kb_id": kb_id,
                            "page_id": p["id"],
                            "page_title": p["title"],
                            "issue_type": "source_outdated",
                            "target_slug": did,
                            "detail": f"来源文档《{doc['title']}》在 Wiki 更新后发生过变更，建议重新核对",
                            "status": "open",
                            "created_at": now,
                        }
                    )

        if len(pages) >= 2:
            for p in pages:
                if in_degree[p["id"]] == 0 and out_degree[p["id"]] == 0:
                    issues.append(
                        {
                            "id": str(uuid.uuid4()),
                            "kb_id": kb_id,
                            "page_id": p["id"],
                            "page_title": p["title"],
                            "issue_type": "orphan_page",
                            "target_slug": "",
                            "detail": f"孤立页面《{p['title']}》尚无任何双链引用或被引用关系",
                            "status": "open",
                            "created_at": now,
                        }
                    )

        for iss in issues:
            conn.execute(
                """
                INSERT INTO wiki_page_issues (id, kb_id, page_id, issue_type, target_slug, detail, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (iss["id"], kb_id, iss["page_id"], iss["issue_type"], iss["target_slug"], iss["detail"], iss["status"], now),
            )
    return issues


def list_wiki_issues(kb_id: str) -> list[dict]:
    with db.db_session() as conn:
        rows = conn.execute(
            """
            SELECT i.*, p.title AS page_title
            FROM wiki_page_issues i
            JOIN wiki_pages p ON p.id = i.page_id
            WHERE i.kb_id = ?
            ORDER BY CASE i.status WHEN 'open' THEN 0 ELSE 1 END, i.created_at DESC
            """,
            (kb_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def fix_wiki_issue(issue_id: str, action: str) -> dict:
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM wiki_page_issues WHERE id = ?", (issue_id,)).fetchone()
        if not row:
            raise ValueError("问题记录不存在。")
        iss = dict(row)
        page = conn.execute("SELECT * FROM wiki_pages WHERE id = ?", (iss["page_id"],)).fetchone()
        if not page:
            raise ValueError("关联 Wiki 页面不存在。")
        page_d = dict(page)

    if action == "create_target" and iss["issue_type"] == "broken_link" and iss["target_slug"]:
        created = create_page(
            kb_id=iss["kb_id"],
            title=iss["target_slug"],
            folder_id=page_d["folder_id"],
            content=f"# {iss['target_slug']}\n\n由健康巡检自动补全的词条页面，欢迎补充详细内容。\n\n相关页面：[[{page_d['title']}]]\n",
            source="ai_ingest",
            note=f"由断链巡检自动创建（来自《{page_d['title']}》）",
        )
        with db.db_session() as conn:
            conn.execute("UPDATE wiki_page_issues SET status = 'resolved' WHERE id = ?", (issue_id,))
        return {"resolved": True, "created_page": created}

    if action == "remove_link" and iss["issue_type"] == "broken_link" and iss["target_slug"]:
        target = re.escape(iss["target_slug"])
        new_content = re.sub(rf"\[\[{target}(?:\|([^\]]+))?\]\]", lambda m: m.group(1) or iss["target_slug"], page_d["content"])
        update_page(page_d["id"], content=new_content, source="manual", note=f"移除失效双链 [[{iss['target_slug']}]]")
        with db.db_session() as conn:
            conn.execute("UPDATE wiki_page_issues SET status = 'resolved' WHERE id = ?", (issue_id,))
        return {"resolved": True}

    with db.db_session() as conn:
        conn.execute("UPDATE wiki_page_issues SET status = 'resolved' WHERE id = ?", (issue_id,))
    return {"resolved": True}


async def compile_docs_to_wiki(
    kb_id: str,
    doc_ids: list[str],
    folder_id: str = "",
    custom_prompt: str = "",
) -> dict:
    """Compile selected knowledge base documents into a structured, interlinked Wiki page using Chat LLM."""
    with db.db_session() as conn:
        kb = conn.execute("SELECT * FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone()
        if not kb:
            raise ValueError("知识库不存在。")
        chat_cfg = _get_model_cfg(conn, kb["chat_model_id"], "chat")
        if not chat_cfg:
            raise ValueError("请先在「模型设置」中配置对话模型（Chat LLM）再执行 AI 编译 Wiki。")

        placeholders = ",".join("?" for _ in doc_ids)
        docs = conn.execute(
            f"SELECT id, title FROM documents WHERE kb_id = ? AND id IN ({placeholders})",
            [kb_id, *doc_ids],
        ).fetchall()
        if not docs:
            raise ValueError("未找到所选文档。")

        chunks = conn.execute(
            f"""
            SELECT d.title AS doc_title, c.page_no, c.section_title, c.content
            FROM chunks c
            JOIN documents d ON d.id = c.doc_id
            WHERE c.kb_id = ? AND c.doc_id IN ({placeholders}) AND c.chunk_type = 'text' AND c.enable_status = 'enabled'
            ORDER BY d.created_at ASC, c.chunk_index ASC
            LIMIT 40
            """,
            [kb_id, *doc_ids],
        ).fetchall()
        existing_titles = [r["title"] for r in conn.execute("SELECT title FROM wiki_pages WHERE kb_id = ?", (kb_id,)).fetchall()]

    if not chunks:
        raise ValueError("所选文档暂无已解析分段，请等待解析完成后再试。")

    doc_titles = [d["title"] for d in docs]
    material = "\n\n".join(
        f"【来源：{c['doc_title']} {f'第{c['page_no']}页' if c['page_no'] else ''} {c['section_title']}】\n{c['content'][:1200]}"
        for c in chunks
    )[:12000]
    existing_hint = "、".join(existing_titles[:30]) if existing_titles else "（暂无现有页面）"

    prompt = (
        "你是高校党建知识库 Wiki 编辑专家。请基于下方原始文档材料，编写一篇结构清晰、严谨规范的 Markdown Wiki 词条页面。\n"
        "要求：\n"
        "1. 严格依据给定材料，不编造条文、时限或规定。\n"
        "2. 合理使用标题层级、要点列表、流程图或步骤表。\n"
        "3. 如正文中涉及现有 Wiki 词条或值得延展的核心概念，请使用 `[[词条名]]` 语法建立双向链接。\n"
        "4. 返回 JSON 对象（不要包含 Markdown 代码块围栏之外的废话）：\n"
        '{"title":"页面标题","summary":"一句话摘要","content":"完整 Markdown 正文"}\n\n'
        f"现有 Wiki 页面标题：{existing_hint}\n"
        f"附加要求：{custom_prompt or '重点提炼流程、条件、材料清单、注意事项与依据条款。'}\n\n"
        f"文档材料（{', '.join(doc_titles)}）：\n{material}"
    )

    raw = await model_client.chat_completion(
        chat_cfg,
        [{"role": "user", "content": prompt}],
        temperature=0.2,
        max_tokens=3000,
        timeout=90.0,
    )

    cleaned = raw.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    title = f"{doc_titles[0]}（专题整理）" if len(doc_titles) == 1 else f"{doc_titles[0]} 等 {len(doc_titles)} 篇文档专题"
    summary = ""
    content = cleaned
    if start != -1 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            if isinstance(parsed, dict) and parsed.get("content"):
                title = str(parsed.get("title") or title).strip()
                summary = str(parsed.get("summary") or "").strip()
                content = str(parsed["content"]).strip()
        except Exception:
            pass

    return create_page(
        kb_id=kb_id,
        title=title,
        folder_id=folder_id,
        content=content,
        summary=summary,
        source_doc_ids=doc_ids,
        source="ai_ingest",
        note=f"AI 编译自：{', '.join(doc_titles)}",
    )
