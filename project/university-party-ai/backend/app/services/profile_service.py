"""AI document profiling, knowledge-base profiling, and automated semantic tagging."""
from __future__ import annotations

import json
import re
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


def generate_doc_profile_sync(chat_cfg: dict[str, Any], doc_title: str, text_head: str) -> dict[str, Any]:
    """Generate structured AI profile (topic, type, scope, sample_questions) for a document."""
    prompt = (
        f"请阅读文档《{doc_title}》的开头部分，提炼该文档的结构化画像，严格输出单个 JSON 对象：\n"
        '{"topic":"核心主题","doc_type":"文件类型(如制度规定/办事指南/讲话汇编/会议纪要)","scope":"适用对象与范围","sample_questions":["示例问题1","示例问题2"]}\n\n'
        f"正文内容：\n{text_head[:3500]}"
    )
    try:
        raw = model_client.chat_completion_sync(
            chat_cfg,
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=400,
            timeout=45.0,
        )
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
        s, e = cleaned.find("{"), cleaned.rfind("}")
        if s != -1 and e > s:
            obj = json.loads(cleaned[s : e + 1])
            if isinstance(obj, dict):
                return {
                    "topic": str(obj.get("topic") or ""),
                    "doc_type": str(obj.get("doc_type") or ""),
                    "scope": str(obj.get("scope") or ""),
                    "sample_questions": [str(q) for q in (obj.get("sample_questions") or [])][:3],
                }
    except Exception:
        pass
    return {}


def auto_tag_document_sync(kb_id: str, doc_id: str, doc_title: str, text_head: str) -> list[str]:
    """Match a document against existing KB tags using Chat LLM."""
    with db.db_session() as conn:
        kb = conn.execute("SELECT chat_model_id FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone()
        tags = [dict(t) for t in conn.execute("SELECT id, name FROM knowledge_tags WHERE kb_id = ?", (kb_id,)).fetchall()]
        chat_cfg = _get_model_cfg(conn, kb["chat_model_id"] if kb else "", "chat")
    if not tags or not chat_cfg:
        return []

    tag_names = [t["name"] for t in tags]
    name_to_id = {t["name"]: t["id"] for t in tags}
    prompt = (
        f"请从候选标签列表 [{', '.join(tag_names)}] 中，为文档《{doc_title}》选择最匹配的 1 到 3 个标签。\n"
        '严格输出 JSON 数组，例如 ["发展党员","组织生活"]；若都不匹配输出 []。\n\n'
        f"文档内容节选：\n{text_head[:2000]}"
    )
    try:
        raw = model_client.chat_completion_sync(
            chat_cfg,
            [{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=128,
            timeout=30.0,
        )
        s, e = raw.find("["), raw.rfind("]")
        if s != -1 and e > s:
            chosen = json.loads(raw[s : e + 1])
            if isinstance(chosen, list):
                matched_ids = [name_to_id[str(n).strip()] for n in chosen if str(n).strip() in name_to_id][:3]
                if matched_ids:
                    with db.db_session() as conn:
                        conn.execute(
                            "UPDATE documents SET tag_id = ?, tag_ids_json = ?, updated_at = ? WHERE id = ?",
                            (matched_ids[0], json.dumps(matched_ids), db.utc_now(), doc_id),
                        )
                    return matched_ids
    except Exception:
        pass
    return []


async def generate_kb_profile(kb_id: str) -> str:
    """Generate and persist a comprehensive AI overview profile for the entire knowledge base."""
    with db.db_session() as conn:
        kb = conn.execute("SELECT * FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone()
        if not kb:
            raise ValueError("知识库不存在。")
        docs = conn.execute(
            "SELECT title, summary, folder_path FROM documents WHERE kb_id = ? AND source_type != 'faq' ORDER BY updated_at DESC LIMIT 30",
            (kb_id,),
        ).fetchall()
        tags = [r["name"] for r in conn.execute("SELECT name FROM knowledge_tags WHERE kb_id = ?", (kb_id,)).fetchall()]
        wiki_cnt = conn.execute("SELECT COUNT(*) FROM wiki_pages WHERE kb_id = ?", (kb_id,)).fetchone()[0]
        graph_cnt = conn.execute("SELECT COUNT(*) FROM graph_entities WHERE kb_id = ?", (kb_id,)).fetchone()[0]
        faq_cnt = conn.execute("SELECT COUNT(*) FROM chunks WHERE kb_id = ? AND chunk_type = 'faq'", (kb_id,)).fetchone()[0]
        chat_cfg = _get_model_cfg(conn, kb["chat_model_id"], "chat")

    doc_lines = [f"- {d['title']}（目录 {d['folder_path']}）：{d['summary'] or '无摘要'}" for d in docs]
    fallback_profile = (
        f"知识库《{kb['name']}》共收录 {len(docs)} 篇文档"
        f"{f'、{faq_cnt} 条问答' if faq_cnt else ''}"
        f"、{wiki_cnt} 篇 Wiki 页面及 {graph_cnt} 个图谱实体。"
        + (f"涵盖标签：{', '.join(tags)}。" if tags else "")
    )

    profile_text = fallback_profile
    if chat_cfg and (docs or faq_cnt or wiki_cnt):
        prompt = (
            f"请根据以下信息，为知识库《{kb['name']}》（简介：{kb['description'] or '无'}）撰写一段 120-220 字的专业简介与适用范围画像，说明它主要收录了哪些核心主题、适合回答哪类业务问题：\n"
            f"标签：{', '.join(tags) or '无'}\n"
            f"Wiki 页面数：{wiki_cnt}，图谱实体数：{graph_cnt}，FAQ 数：{faq_cnt}\n"
            f"文档清单：\n" + ("\n".join(doc_lines[:20]) or "暂无文档")
        )
        try:
            res = await model_client.chat_completion(chat_cfg, [{"role": "user", "content": prompt}], temperature=0.3, max_tokens=400)
            if res.strip():
                profile_text = res.strip()
        except Exception:
            pass

    with db.db_session() as conn:
        conn.execute(
            "UPDATE knowledge_bases SET generated_profile = ?, updated_at = ? WHERE id = ?",
            (profile_text, db.utc_now(), kb_id),
        )
    return profile_text
