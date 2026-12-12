"""Comprehensive unit and integration tests for the self-hosted KB & RAG Q&A system."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, patch

import numpy as np
import pymupdf
import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_DIR = REPO_ROOT / "project" / "university-party-ai" / "backend"
REF_DOCX = REPO_ROOT / "docs" / "university-party-ai" / "reference" / "中国共产党概述.docx"

sys.path.insert(0, str(BACKEND_DIR))


def _fake_vec(text: str, dim: int = 16) -> np.ndarray:
    """Deterministic unit vector generator sensitive to Chinese & English keywords."""
    vec = np.zeros(dim, dtype=np.float32)
    # Semantic buckets for test assertions
    buckets = {
        "发展": 0, "入党": 0, "积极分子": 0, "预备党员": 1, "转正": 1,
        "组织关系": 2, "转接": 2, "三会一课": 3, "党支部": 3,
        "党章": 4, "纪律": 4, "习近平": 5, "红色": 6, "扫描": 7, "测试": 8,
    }
    for kw, idx in buckets.items():
        if kw in text:
            vec[idx] += 3.0
    for ch in text:
        vec[ord(ch) % dim] += 0.25
    norm = float(np.linalg.norm(vec))
    return (vec / norm) if norm > 0 else np.ones(dim, dtype=np.float32) / np.sqrt(dim)


@pytest.fixture()
def isolated_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PARTY_AI_DATA_DIR", str(data_dir))
    monkeypatch.setenv("PARTY_AI_DB_PATH", str(data_dir / "party-ai.sqlite"))
    monkeypatch.setenv("PARTY_AI_TESTING", "1")

    from app import config, db, main
    from app.services import ingest_worker, model_client

    monkeypatch.setattr(config, "DATA_DIR", data_dir)
    monkeypatch.setattr(config, "DB_PATH", data_dir / "party-ai.sqlite")
    monkeypatch.setattr(config, "UPLOAD_DIR", data_dir / "uploads")
    monkeypatch.setattr(config, "IMAGE_DIR", data_dir / "images")
    config.ensure_dirs()
    db.init_db(config.DB_PATH)

    # Mock embedding calls deterministically
    async def mock_embed_async(_cfg, texts, timeout=60.0):
        return np.vstack([_fake_vec(t) for t in texts])

    def mock_embed_sync(_cfg, texts, timeout=60.0):
        return np.vstack([_fake_vec(t) for t in texts])

    monkeypatch.setattr(model_client, "embed_texts", mock_embed_async)
    monkeypatch.setattr(model_client, "embed_texts_sync", mock_embed_sync)

    # No live summary or profile calls in isolated tests. Tests may supply specific replies.
    monkeypatch.setattr(model_client, "chat_completion_sync", lambda *a, **kw: "")

    # Seed default chat & embedding models
    with db.db_session() as conn:
        now = db.utc_now()
        conn.execute(
            "INSERT INTO models (id, name, type, base_url, model_name, api_key, dimension, is_default, created_at, updated_at) VALUES (?, ?, 'chat', 'http://127.0.0.1:9999/v1', 'mock-chat', 'k', 0, 1, ?, ?)",
            ("m-chat", "Mock Chat", now, now),
        )
        conn.execute(
            "INSERT INTO models (id, name, type, base_url, model_name, api_key, dimension, is_default, created_at, updated_at) VALUES (?, ?, 'embedding', 'http://127.0.0.1:9999/v1', 'mock-emb', 'k', 16, 1, ?, ?)",
            ("m-emb", "Mock Emb", now, now),
        )
        conn.execute(
            "INSERT INTO models (id, name, type, base_url, model_name, api_key, dimension, is_default, created_at, updated_at) VALUES (?, ?, 'rerank', 'http://127.0.0.1:9999/v1', 'mock-rerank', 'k', 0, 1, ?, ?)",
            ("m-rerank", "Mock Rerank", now, now),
        )

    # Run document enqueue synchronously during unit tests for deterministic assertions
    monkeypatch.setattr(ingest_worker, "enqueue_document", lambda doc_id: ingest_worker.process_document_sync(doc_id))

    with TestClient(main.app) as client:
        yield client, tmp_path


def test_fts5_sanitization_and_chinese_search(isolated_app):
    from app import db

    q1 = db.sanitize_fts5_query('发展党员（一）"C++"? 2026-12* OR AND!')
    assert q1
    assert "发展" in q1
    # Must execute cleanly in SQLite FTS5 without syntax errors
    with db.db_session() as conn:
        rows = conn.execute("SELECT chunk_id FROM chunks_fts WHERE chunks_fts MATCH ?", (q1,)).fetchall()
        assert rows == []
    assert db.sanitize_fts5_query("   ...---   ") == ""


def test_parsers_docx_xlsx_pdf_and_rapidocr(isolated_app):
    _, tmp_path = isolated_app
    from app.parsers import document_parser

    # 1. Real reference DOCX in repo
    if REF_DOCX.is_file():
        segs, ocr_cnt = document_parser.parse_file(REF_DOCX, ".docx")
        assert ocr_cnt == 0
        assert segs and len(segs[0].text) > 100

    # 2. XLSX workbook
    xlsx_path = tmp_path / "sample.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "党建制度"
    ws.append(["制度名称", "周期"])
    ws.append(["三会一课", "每月一次支部党员大会按季度召开"])
    wb.save(xlsx_path)
    segs, _ = document_parser.parse_file(xlsx_path, ".xlsx")
    assert len(segs) == 1
    assert "三会一课" in segs[0].text

    # 3. Text PDF + Image-only scanned PDF page -> RapidOCR
    img = Image.new("RGB", (680, 160), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    font = None
    for fpath in [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"]:
        if Path(fpath).is_file():
            font = ImageFont.truetype(fpath, 36)
            break
    draw.text((30, 50), "PARTY OCR TEST 2026", fill=(0, 0, 0), font=font)
    png_path = tmp_path / "scan.png"
    img.save(png_path)

    # Direct PNG OCR
    png_segs, png_ocr = document_parser.parse_file(png_path, ".png", ocr_engine="rapidocr")
    assert png_ocr == 1
    assert png_segs and ("PARTY" in png_segs[0].text.upper() or "2026" in png_segs[0].text)

    # Mixed PDF (page 1 text, page 2 embedded scan image)
    pdf_path = tmp_path / "mixed.pdf"
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((50, 80), "This is a native text PDF page with enough characters for direct extraction without OCR.")
    p2 = doc.new_page()
    p2.insert_image(pymupdf.Rect(20, 20, 620, 160), filename=str(png_path))
    doc.save(pdf_path)
    doc.close()

    pdf_segs, pdf_ocr = document_parser.parse_file(pdf_path, ".pdf", ocr_engine="rapidocr")
    assert pdf_ocr == 1
    assert any(s.page_no == 1 and s.source_type == "text" for s in pdf_segs)
    assert any(s.page_no == 2 and s.source_type == "ocr" for s in pdf_segs)


def test_chunker_respects_config_and_headings():
    from app.parsers.document_parser import ParsedSegment
    from app.services.chunker import chunk_segments

    text = "# 第一章 总则\n" + ("发展党员应当把政治标准放在首位。" * 25) + "\n\n# 第二章 培养\n" + ("入党积极分子培养教育期满一年。" * 25)
    items = chunk_segments([ParsedSegment(page_no=1, section_title="", text=text)], chunk_size=200, chunk_overlap=30)
    assert len(items) >= 3
    assert any("第一章 总则" in c.section_title for c in items)
    assert any("第二章 培养" in c.section_title for c in items)


def test_kb_upload_edit_chunk_retrieve_test_and_faq(isolated_app, monkeypatch: pytest.MonkeyPatch):
    client, _ = isolated_app
    from app.services import model_client

    # Create document KB
    kb_resp = client.post(
        "/api/kbs",
        json={"name": "党建制度测试库", "description": "测试混合检索与分段修订", "kb_type": "document"},
    )
    assert kb_resp.status_code == 200
    kb_id = kb_resp.json()["id"]

    # Upload markdown document
    md_content = (
        "# 发展党员流程\n"
        "发展党员工作包括申请入党、入党积极分子的确定和培养教育、发展对象的确定和考察、预备党员的接收、预备党员的教育考察和转正五个主要阶段。\n\n"
        "# 组织关系转接\n"
        "党员外出工作学习时间超过六个月的，应当及时办理党员组织关系转接手续，开具介绍信或通过全国党员管理信息系统线上转接。"
    ).encode("utf-8")

    up = client.post(
        f"/api/kbs/{kb_id}/documents/upload",
        files=[("files", ("party_rules.md", md_content, "text/markdown"))],
    )
    assert up.status_code == 200
    doc_id = up.json()[0]["id"]
    docs_list = client.get(f"/api/kbs/{kb_id}/documents").json()
    doc = next(d for d in docs_list if d["id"] == doc_id)
    assert doc["parse_status"] == "completed"
    assert doc["chunk_count"] >= 1

    # Inspect chunks
    chunks_resp = client.get(f"/api/documents/{doc_id}/chunks")
    assert chunks_resp.status_code == 200
    chunks_data = chunks_resp.json()["items"]
    assert len(chunks_data) >= 1
    first_chunk = chunks_data[0]

    # Edit chunk and verify revision history & immediate FTS5 indexing
    patch_resp = client.patch(
        f"/api/chunks/{first_chunk['id']}",
        json={"content": first_chunk["content"] + "\n补充条款：党支部每季度开展一次集中校核。", "note": "人工补充"},
    )
    assert patch_resp.status_code == 200
    patched = patch_resp.json()
    assert len(patched["revisions"]) == 1
    assert patched["revisions"][0]["note"] == "人工补充"

    # Retrieval test: hybrid mode
    rt_resp = client.post(
        "/api/retrieve-test",
        json={
            "query": "集中校核",
            "kb_ids": [kb_id],
            "mode": "hybrid",
            "vector_threshold": 0.1,
            "keyword_threshold": 0.1,
        },
    )
    assert rt_resp.status_code == 200
    hits = rt_resp.json()["hits"]
    assert hits and "集中校核" in hits[0]["content"]
    assert hits[0]["keyword_score"] > 0

    # Retrieval test with mocked Rerank
    async def mock_rerank(_cfg, _q, docs, top_n, timeout=45.0):
        return [{"index": i, "score": 0.95 - i * 0.1} for i in range(min(top_n, len(docs)))]

    monkeypatch.setattr(model_client, "rerank_documents", mock_rerank)
    rt_rerank = client.post(
        "/api/retrieve-test",
        json={
            "query": "发展党员主要阶段",
            "kb_ids": [kb_id],
            "mode": "hybrid",
            "enable_rerank": True,
            "rerank_threshold": 0.3,
        },
    )
    assert rt_rerank.status_code == 200
    rhits = rt_rerank.json()["hits"]
    assert rhits and rhits[0]["rerank_score"] >= 0.9

    # Create FAQ KB and test retrieval
    faq_kb = client.post("/api/kbs", json={"name": "党务FAQ", "kb_type": "faq"}).json()
    faq_id = faq_kb["id"]
    client.post(
        f"/api/kbs/{faq_id}/faq",
        json={
            "question": "预备党员预备期是多长时间？",
            "similar_questions": ["预备期几年转正"],
            "answer": "预备党员的预备期为一年，从支部大会通过其为预备党员之日算起。",
        },
    )
    faq_test = client.post(
        "/api/retrieve-test",
        json={"query": "预备期几年转正", "kb_ids": [faq_id], "mode": "hybrid", "vector_threshold": 0.1, "keyword_threshold": 0.1},
    ).json()
    assert faq_test["hits"]
    assert "预备期为一年" in faq_test["hits"][0]["answer_content"]


def test_chat_pipeline_sse_think_and_web_fallback(isolated_app, monkeypatch: pytest.MonkeyPatch):
    client, _ = isolated_app
    from app.services import model_client, websearch

    kb = client.post("/api/kbs", json={"name": "问答测试库", "kb_type": "document"}).json()
    kb_id = kb["id"]
    client.post(
        f"/api/kbs/{kb_id}/documents/manual",
        json={"title": "三会一课规定", "content": "党支部应当严格落实“三会一课”制度，定期召开支部党员大会、支委会和党小组会。"},
    )

    async def mock_chat_comp(_cfg, messages, **_kw):
        user_msg = messages[-1]["content"]
        if "JSON 输出" in user_msg:
            return '{"rewrite_query":"三会一课制度有哪些要求","intent":"kb_search"}'
        return "三会一课制度规定"

    async def mock_stream(_cfg, _messages, **_kw):
        # Simulate split <think> tag across delta chunks
        for ev in [
            {"type": "thinking", "content": "先核对【资料1】原文"},
            {"type": "delta", "content": "根据【资料1】，党支部应定期召开"},
            {"type": "delta", "content": "支部党员大会、支委会和党小组会。"},
        ]:
            yield ev

    monkeypatch.setattr(model_client, "chat_completion", mock_chat_comp)
    monkeypatch.setattr(model_client, "chat_completion_stream", mock_stream)

    sess = client.post("/api/sessions", json={"kb_ids": [kb_id]}).json()
    with client.stream("POST", f"/api/sessions/{sess['id']}/chat", json={"query": "三会一课是什么？"}) as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())
    assert "event: rewrite" in body
    assert "event: references" in body
    assert "event: thinking" in body
    assert "event: delta" in body
    assert "event: done" in body
    assert "三会一课规定" in body

    # Empty KB hit -> triggers open-websearch fallback
    async def mock_rewrite_miss(_cfg, messages, **_kw):
        user_msg = messages[-1]["content"]
        if "JSON 输出" in user_msg:
            return '{"rewrite_query":"2026年全国高校党建工作会议新闻","intent":"kb_search"}'
        return "全国高校党建会议"

    monkeypatch.setattr(model_client, "chat_completion", mock_rewrite_miss)
    monkeypatch.setattr(
        websearch,
        "search_web",
        AsyncMock(return_value=[{"source": "web", "knowledge_title": "新华网报道", "content": "会议强调推进高校党建高质量发展。", "url": "https://www.news.cn/test"}]),
    )

    sess2 = client.post("/api/sessions", json={"kb_ids": [kb_id], "settings": {"vector_threshold": 0.99, "keyword_threshold": 0.99}}).json()
    with client.stream("POST", f"/api/sessions/{sess2['id']}/chat", json={"query": "2026年全国高校党建工作会议有什么新闻？"}) as resp2:
        assert resp2.status_code == 200
        body2 = "".join(resp2.iter_text())
    assert '"used_web_fallback": true' in body2
    assert "新华网报道" in body2


def test_folders_images_auto_tag_and_kb_profile(isolated_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    client, _ = isolated_app
    from app.services import model_client

    kb = client.post(
        "/api/kbs",
        json={
            "name": "多模态与目录测试库",
            "kb_type": "document",
            "auto_tag_config": {"enabled": True},
            "profile_config": {"enabled": True},
        },
    ).json()
    kb_id = kb["id"]

    # Create tag + folder
    tag = client.post(f"/api/kbs/{kb_id}/tags", json={"name": "党章党规"}).json()
    folder = client.post(f"/api/kbs/{kb_id}/folders", json={"name": "2026通知", "parent_path": "/"}).json()
    assert folder["path"] == "/2026通知"

    # Mock LLM for summary, doc profile, auto-tag, and KB profile
    def mock_chat_sync(_cfg, messages, **_kw):
        p = messages[-1]["content"]
        if "候选标签列表" in p:
            return '["党章党规"]'
        if "结构化画像" in p:
            return '{"topic":"党费收缴规范","doc_type":"制度规定","scope":"高校基层党组织","sample_questions":["党费标准是多少？"]}'
        return "该文档规定了高校基层党组织党费收缴与管理要求。"

    async def mock_chat_async(_cfg, messages, **_kw):
        return "本知识库重点收录2026年高校党建制度与党费管理规范。"

    monkeypatch.setattr(model_client, "chat_completion_sync", mock_chat_sync)
    monkeypatch.setattr(model_client, "chat_completion", mock_chat_async)

    # Create a PDF containing an embedded image (>= 64x64)
    img = Image.new("RGB", (240, 120), color=(255, 255, 255))
    ImageDraw.Draw(img).text((20, 40), "DUES 2026", fill=(0, 0, 0))
    img_path = tmp_path / "embed.png"
    img.save(img_path)

    pdf_path = tmp_path / "dues.pdf"
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((40, 60), "关于高校党员党费收缴使用和管理的规定，各党支部应当按月足额收缴党费。", fontname="china-s")
    page.insert_image(pymupdf.Rect(40, 100, 280, 220), filename=str(img_path))
    pdf.save(pdf_path)
    pdf.close()

    up = client.post(
        f"/api/kbs/{kb_id}/documents/upload",
        data={"folder_path": "/2026通知", "relative_paths": json.dumps(["子目录/dues.pdf"])},
        files=[("files", ("dues.pdf", pdf_path.read_bytes(), "application/pdf"))],
    )
    assert up.status_code == 200
    doc_id = up.json()[0]["id"]

    # Check folder hierarchy auto-created & recursive folder filter
    folders = client.get(f"/api/kbs/{kb_id}/folders").json()
    assert any(f["path"] == "/2026通知/子目录" for f in folders)
    docs_in_folder = client.get(f"/api/kbs/{kb_id}/documents?folder_path=/2026通知").json()
    assert len(docs_in_folder) == 1
    assert docs_in_folder[0]["tag_id"] == tag["id"]
    assert docs_in_folder[0]["profile"]["doc_type"] == "制度规定"

    # Folder-scoped retrieval filter
    hit_in = client.post(
        "/api/retrieve-test",
        json={"query": "党费收缴", "kb_ids": [kb_id], "folder_path": "/2026通知", "vector_threshold": 0.1, "keyword_threshold": 0.1},
    ).json()
    assert hit_in["hits"]
    hit_out = client.post(
        "/api/retrieve-test",
        json={"query": "党费收缴", "kb_ids": [kb_id], "folder_path": "/其他目录", "vector_threshold": 0.1, "keyword_threshold": 0.1},
    ).json()
    assert hit_out["hits"] == []

    # Check extracted image gallery & raw serving
    imgs = client.get(f"/api/kbs/{kb_id}/images").json()
    assert len(imgs) == 1
    raw_img = client.get(imgs[0]["url"])
    assert raw_img.status_code == 200
    assert len(raw_img.content) > 50

    # Generate KB AI profile
    prof = client.post(f"/api/kbs/{kb_id}/profile/generate").json()
    assert "2026年高校党建" in prof["generated_profile"]


def test_wiki_full_lifecycle_and_rag(isolated_app, monkeypatch: pytest.MonkeyPatch):
    client, _ = isolated_app
    from app.services import model_client

    kb = client.post("/api/kbs", json={"name": "Wiki全功能库", "kb_type": "document"}).json()
    kb_id = kb["id"]

    # Upload a source doc for AI compilation
    client.post(
        f"/api/kbs/{kb_id}/documents/manual",
        json={"title": "发展党员细则", "content": "入党积极分子需经过一年以上培养教育，方可列为发展对象。"},
    )
    docs = client.get(f"/api/kbs/{kb_id}/documents").json()
    doc_id = docs[0]["id"]

    # Folder & pages CRUD with [[wikilink]]
    wf = client.post(f"/api/kbs/{kb_id}/wiki/folders", json={"name": "核心流程"}).json()
    p1 = client.post(
        f"/api/kbs/{kb_id}/wiki/pages",
        json={
            "title": "发展党员总览",
            "folder_id": wf["id"],
            "content": "发展党员包含[[积极分子培养]]和[[未建页面词条]]两个重点环节。",
        },
    ).json()
    p2 = client.post(
        f"/api/kbs/{kb_id}/wiki/pages",
        json={
            "title": "积极分子培养",
            "folder_id": wf["id"],
            "content": "对入党积极分子指定一至两名正式党员作培养联系人，定期考察。",
        },
    ).json()
    p3 = client.post(
        f"/api/kbs/{kb_id}/wiki/pages",
        json={"title": "孤立短页", "content": "太短了"},
    ).json()

    # Backlink check on p2
    p2_detail = client.get(f"/api/wiki/pages/{p2['id']}").json()
    assert any(b["id"] == p1["id"] for b in p2_detail["backlinks"])

    # Revision & rollback check
    client.patch(
        f"/api/wiki/pages/{p2['id']}",
        json={"content": "修改后的误内容", "note": "误操作"},
    )
    revs = client.get(f"/api/wiki/pages/{p2['id']}/revisions").json()
    assert len(revs) == 2
    v1_id = revs[-1]["id"]
    rolled = client.post(f"/api/wiki/pages/{p2['id']}/rollback", json={"revision_id": v1_id}).json()
    assert "培养联系人" in rolled["content"]

    # Wiki Graph check
    wgraph = client.get(f"/api/kbs/{kb_id}/wiki/graph").json()
    assert len(wgraph["nodes"]) == 3
    assert any(e["source"] == p1["id"] and e["target"] == p2["id"] for e in wgraph["edges"])

    # Health issues scan & auto-fix
    issues = client.post(f"/api/kbs/{kb_id}/wiki/issues/scan").json()
    issue_types = {i["issue_type"] for i in issues}
    assert "broken_link" in issue_types
    assert "empty_content" in issue_types
    assert "orphan_page" in issue_types

    broken = next(i for i in issues if i["issue_type"] == "broken_link")
    fix_res = client.post(f"/api/wiki/issues/{broken['id']}/fix", json={"action": "create_target"}).json()
    assert fix_res["created_page"]["title"] == "未建页面词条"

    # AI compile docs -> Wiki
    async def mock_compile_chat(_cfg, messages, **_kw):
        return '{"title":"AI整理：发展党员时间线","summary":"汇总培养期规定","content":"# 发展党员时间线\\n\\n参考 [[发展党员总览]]，积极分子需满一年培养教育。"}'

    monkeypatch.setattr(model_client, "chat_completion", mock_compile_chat)
    compiled = client.post(
        f"/api/kbs/{kb_id}/wiki/compile",
        json={"doc_ids": [doc_id], "folder_id": wf["id"]},
    ).json()
    assert compiled["title"] == "AI整理：发展党员时间线"
    assert doc_id in compiled["source_doc_ids"]

    # Wiki RAG retrieval
    rt = client.post(
        "/api/retrieve-test",
        json={"query": "培养联系人", "kb_ids": [kb_id], "mode": "hybrid", "include_wiki": True, "vector_threshold": 0.1, "keyword_threshold": 0.1},
    ).json()
    assert any(h["chunk_type"] == "wiki" and "积极分子培养" in h["doc_title"] for h in rt["hits"])


def test_knowledge_graph_extract_crud_and_graphrag(isolated_app, monkeypatch: pytest.MonkeyPatch):
    client, _ = isolated_app
    from app.services import model_client

    kb = client.post(
        "/api/kbs",
        json={
            "name": "GraphRAG测试库",
            "kb_type": "document",
            "indexing_config": {"vector_enabled": True, "keyword_enabled": True, "wiki_enabled": True, "graph_enabled": True},
            "extract_config": {"enabled": True, "tags": ["前置阶段", "负责组织"], "text": ""},
        },
    ).json()
    kb_id = kb["id"]

    def mock_chat_sync(_cfg, messages, **_kw):
        p = messages[-1]["content"]
        if "知识图谱抽取助手" in p:
            return json.dumps(
                {
                    "nodes": [
                        {"name": "政治审查", "type": "阶段", "description": "确定发展对象前必须进行政治审查"},
                        {"name": "基层党委", "type": "组织", "description": "负责审批预备党员"},
                    ],
                    "relations": [
                        {"source": "基层党委", "type": "负责审批", "target": "政治审查", "description": "党委负责核查政审材料"},
                    ],
                },
                ensure_ascii=False,
            )
        return "政治审查规定"

    monkeypatch.setattr(model_client, "chat_completion_sync", mock_chat_sync)
    client.post(
        f"/api/kbs/{kb_id}/documents/manual",
        json={"title": "政审工作要求", "content": "确定为发展对象前，党支部必须对其进行严格的政治审查，并报基层党委预审。"},
    )

    graph_data = client.get(f"/api/kbs/{kb_id}/graph").json()
    assert len(graph_data["nodes"]) >= 2
    assert any(e["label"] == "负责审批" for e in graph_data["edges"])

    # Manual entity & relation CRUD
    e_new = client.post(
        f"/api/kbs/{kb_id}/graph/entities",
        json={"name": "函调证明", "entity_type": "材料", "description": "政审所需外部证明材料"},
    ).json()
    pol_id = next(n["id"] for n in graph_data["nodes"] if n["title"] == "政治审查")
    rel = client.post(
        f"/api/kbs/{kb_id}/graph/relations",
        json={"source_entity_id": pol_id, "target_entity_id": e_new["id"], "relation_type": "需要材料"},
    ).json()
    assert rel["relation_type"] == "需要材料"

    # GraphRAG 1-hop boost during retrieval (query mentions 基层党委 -> reaches 政治审查 chunk!)
    rt_graph = client.post(
        "/api/retrieve-test",
        json={
            "query": "基层党委",
            "kb_ids": [kb_id],
            "mode": "hybrid",
            "include_graph": True,
            "vector_threshold": 0.99,
            "keyword_threshold": 0.99,
        },
    ).json()
    assert rt_graph["hits"]
    assert "graph" in rt_graph["hits"][0]["match_sources"]


def test_readiness_providers_chunk_preview_and_batch_ops(isolated_app):
    client, _ = isolated_app

    # 1. Provider presets & system readiness
    providers = client.get("/api/models/providers").json()
    assert any(p["id"] == "deepseek" for p in providers)
    assert any(p["id"] == "ollama" and p["source"] == "local" for p in providers)

    readiness = client.get("/api/system/readiness").json()
    assert readiness["has_chat_model"] is True
    assert readiness["has_embedding_model"] is True
    assert readiness["rapidocr_ready"] is True
    assert readiness["ready_for_kb"] is True
    assert readiness["ready_for_chat"] is True

    # 2. Live chunk preview before uploading
    prev = client.post(
        "/api/chunk-preview",
        json={
            "text": "# 第一章 总则\n" + ("党员应当履行义务。" * 20) + "\n\n# 第二章 组织\n" + ("支部大会每季度召开一次。" * 20),
            "chunk_size": 150,
            "chunk_overlap": 20,
        },
    ).json()
    assert prev["total"] >= 3
    assert any("第一章 总则" in c["section_title"] for c in prev["chunks"])

    # 3. Create KB via initialization wizard payload with preset tags & wiki folders
    kb = client.post(
        "/api/kbs",
        json={
            "name": "向导初始化库",
            "kb_type": "document",
            "preset_tags": ["党章党规", "组织生活"],
            "preset_wiki_folders": ["制度总则", "办事流程"],
        },
    ).json()
    kb_id = kb["id"]
    assert kb["readiness"]["ready"] is True
    assert len(kb["tags"]) == 2
    wiki_folders = client.get(f"/api/kbs/{kb_id}/wiki/folders").json()
    assert {wf["name"] for wf in wiki_folders} == {"制度总则", "办事流程"}

    # 4. Batch document operations (move, tag, disable, enable, delete)
    d1 = client.post(f"/api/kbs/{kb_id}/documents/manual", json={"title": "文档一", "content": "内容一：组织生活会制度。"}).json()
    d2 = client.post(f"/api/kbs/{kb_id}/documents/manual", json={"title": "文档二", "content": "内容二：民主评议党员。"}).json()
    tag_id = kb["tags"][0]["id"]

    res_move = client.post(
        f"/api/kbs/{kb_id}/documents/batch",
        json={"doc_ids": [d1["id"], d2["id"]], "action": "move", "folder_path": "/归档/2026"},
    ).json()
    assert res_move["affected"] == 2

    client.post(f"/api/kbs/{kb_id}/documents/batch", json={"doc_ids": [d1["id"]], "action": "tag", "tag_id": tag_id})
    client.post(f"/api/kbs/{kb_id}/documents/batch", json={"doc_ids": [d2["id"]], "action": "disable"})

    docs = {d["id"]: d for d in client.get(f"/api/kbs/{kb_id}/documents").json()}
    assert docs[d1["id"]]["folder_path"] == "/归档/2026"
    assert docs[d1["id"]]["tag_id"] == tag_id
    assert docs[d2["id"]]["enable_status"] == "disabled"

    client.post(f"/api/kbs/{kb_id}/documents/batch", json={"doc_ids": [d2["id"]], "action": "delete"})
    assert len(client.get(f"/api/kbs/{kb_id}/documents").json()) == 1


def test_rebuild_preserves_edits_and_failure_keeps_old_index(isolated_app, monkeypatch):
    client, _ = isolated_app
    from app import db
    from app.services import ingest_worker, model_client

    monkeypatch.setattr(ingest_worker._EXECUTOR, "submit", lambda fn, *args: fn(*args))
    kid = client.post("/api/kbs", json={"name": "校订"}).json()["id"]
    did = client.post(f"/api/kbs/{kid}/documents/manual",
                      json={"title": "原件", "content": "原始正文"}).json()["id"]
    url = f"/api/documents/{did}"
    cid = client.get(url + "/chunks").json()["items"][0]["id"]
    client.patch(f"/api/chunks/{cid}", json={"content": "校订记录", "enable_status": "disabled"}).raise_for_status()
    client.post(url + "/chunks", json={"content": "保留修订"}).raise_for_status()
    client.post(f"/api/kbs/{kid}/wiki/pages", json={"title": "试验", "content": "保留修订"}).raise_for_status()
    before = client.get(url + "/chunks").json()["items"]
    client.post(f"/api/kbs/{kid}/reindex").raise_for_status()
    assert client.get(f"/api/kbs/{kid}").json()["index_status"] == "completed"
    assert client.get(url + "/chunks").json()["items"] == before
    assert before[0]["revisions"] and before[0]["enable_status"] == "disabled"
    with db.db_session() as conn:
        assert conn.execute("SELECT count(*) FROM kb_vec_16").fetchone()[0] == 3
    payload = {"query": "保留修订", "kb_ids": [kid], "vector_threshold": 0.0}
    hits = client.post("/api/retrieve-test", json=payload).json()["hits"]
    assert len(hits) == 2 and all(h["chunk_id"] != cid for h in hits)
    with patch.object(model_client, "embed_texts_sync", side_effect=ValueError("测试中断")):
        client.post(f"/api/kbs/{kid}/reindex").raise_for_status()
    assert client.get(f"/api/kbs/{kid}").json()["index_status"] == "failed"
    assert client.post("/api/retrieve-test", json=payload).json()["hits"] == hits
    client.post(url + "/reparse").raise_for_status()
    assert client.get(url + "/chunks").json()["items"][0]["content"] == "原始正文"
    client.post(url + "/restore-chunks").raise_for_status()
    assert client.get(url + "/chunks").json()["items"] == before
    client.delete(f"/api/kbs/{kid}").raise_for_status()
    with db.db_session() as conn:
        assert conn.execute("SELECT count(*) FROM kb_vec_16").fetchone()[0] == 0


def test_model_spaces_are_isolated_and_locked(isolated_app, monkeypatch):
    from app.services import model_client
    client, _ = isolated_app

    def embed(cfg, texts):
        offset = int(cfg["model_name"][-1])
        return np.eye(cfg["dimension"], dtype=np.float32)[[offset] * len(texts)]

    async def async_embed(cfg, texts):
        return embed(cfg, texts)

    monkeypatch.setattr(model_client, "embed_texts_sync", embed)
    monkeypatch.setattr(model_client, "embed_texts", async_embed)
    models, kids = [], []
    for i, dimension in enumerate((16, 16, 32)):
        model = client.post("/api/models", json={"name": f"m{i}", "type": "embedding",
            "model_name": f"emb{i}", "dimension": dimension, "base_url": "http://127.0.0.1:1/v1"}).json()
        models.append(model["id"])
        kid = client.post("/api/kbs", json={"name": f"k{i}", "embedding_model_id": model["id"]}).json()["id"]
        kids.append(kid)
        client.post(f"/api/kbs/{kid}/documents/manual", json={"title": f"d{i}", "content": "联合检索"}).raise_for_status()
    result = client.post("/api/retrieve-test", json={"query": "联合检索", "kb_ids": kids, "mode": "vector",
                                                      "vector_threshold": 0.95}).json()
    assert {hit["kb_id"] for hit in result["hits"]} == set(kids)
    for alt in models[1:]:
        assert client.patch(f"/api/kbs/{kids[0]}", json={"embedding_model_id": alt}).status_code == 409
    assert client.patch(f"/api/models/{models[0]}", json={"model_name": "swapped"}).status_code == 409
    assert client.delete(f"/api/models/{models[0]}").status_code == 409
    assert client.patch(f"/api/models/{models[0]}", json={"api_key": "replacement"}).is_success


def test_filters_before_topk_and_route_switches(isolated_app):
    client, _ = isolated_app
    from app.services import model_client

    kid = client.post("/api/kbs", json={"name": "范围验证"}).json()["id"]
    url = f"/api/kbs/{kid}"

    def search(**options):
        payload = dict(query="filterprobe", kb_ids=[kid], embedding_top_k=1, mode="keyword",
                       vector_threshold=0, **options)
        return client.post("/api/retrieve-test", json=payload).json()["hits"]

    for i in range(8):
        client.post(url + "/documents/manual", json={"title": str(i), "content": "filterprobe"}).raise_for_status()
    doc = client.post(url + "/documents/manual", json={"title": "目标", "content": "filterprobe " + "extra " * 40}).json()
    tags = [client.post(url + "/tags", json={"name": t}).json()["id"] for t in ["甲", "乙"]]
    client.patch("/api/documents/" + doc["id"], json={"tag_ids": tags}).raise_for_status()
    assert search(doc_ids=[doc["id"]])[0]["doc_id"] == doc["id"]
    assert search(tag_ids=tags[1:])[0]["doc_id"] == doc["id"]
    client.post(url + "/wiki/pages", json={"title": "全局", "content": "filterprobe"}).raise_for_status()
    assert not search(folder_path="/不存在")
    client.patch(url, json={"indexing_config": {"keyword_enabled": False, "vector_enabled": False,
                                                 "wiki_enabled": False}}).raise_for_status()
    with patch.object(model_client, "embed_texts", new_callable=AsyncMock) as embed:
        for mode in ["keyword", "hybrid", "vector"]:
            res = client.post("/api/retrieve-test", json={"query": "filterprobe", "kb_ids": [kid], "mode": mode})
            assert res.json()["hits"] == []
        embed.assert_not_awaited()
    faq = client.post("/api/kbs", json={"name": "问答", "kb_type": "faq"}).json()["id"]
    tag = client.post(f"/api/kbs/{faq}/tags", json={"name": "高校"}).json()["id"]
    client.post(f"/api/kbs/{faq}/faq", json={"question": "filterprobe", "answer": "答复", "tag_id": tag})
    hits = client.post("/api/retrieve-test", json={"query": "filterprobe", "kb_ids": [faq],
                                                    "tag_ids": [tag], "mode": "keyword"}).json()["hits"]
    assert [h["answer_content"] for h in hits] == ["答复"]


def test_web_and_history_off_even_for_explicit_web_intent():
    from app.pipeline import chat_pipeline as cp
    ctx = cp.ChatContext("sid", "新问题", ["kb"], {"enable_web_search": False, "max_rounds": 0},
                         [{"role": "user", "content": "不应发送的历史"}])
    with patch.object(cp.model_client, "chat_completion", new_callable=AsyncMock,
                      return_value='{"intent":"web_search"}') as rewrite, \
            patch.object(cp.websearch, "search_web", new_callable=AsyncMock) as web:
        asyncio.run(cp.plugin_rewrite_and_intent(ctx, {}))
        assert ctx.intent == "kb_search"
        assert "不应发送的历史" not in str(rewrite.call_args.args)
        assert "不应发送的历史" not in str(cp._build_generation_messages(ctx))
        for intent in ("web_search", "kb_search"):
            ctx.intent = intent
            asyncio.run(cp.plugin_web_fallback(ctx))
        web.assert_not_awaited()


def test_legacy_vector_backfill_is_idempotent_and_filters_disabled_parents(isolated_app):
    """Rows produced by the old schema have blobs and no sqlite-vec tables."""
    client, _ = isolated_app
    from app import db
    from app.services import retriever

    kid = client.post("/api/kbs", json={"name": "存量数据"}).json()["id"]
    now = db.utc_now()
    with db.db_session() as conn:
        conn.execute("UPDATE knowledge_bases SET embedding_model_id='' WHERE id=?", (kid,))
        conn.execute("""INSERT INTO documents(id,kb_id,title,created_at,updated_at,parse_status)
                        VALUES('legacy',?,'旧文档',?,?,'completed')""", (kid, now, now))
        for cid, idx, status, kind, parent in [
            ("active", 0, "enabled", "text", ""),
            ("hidden", 1, "disabled", "text", ""),
            ("generated", 2, "enabled", "generated_question", "hidden"),
        ]:
            conn.execute("""INSERT INTO chunks(id,kb_id,doc_id,chunk_index,content,enable_status,
                chunk_type,parent_chunk_id,embedding,embedding_dim,created_at,updated_at)
                VALUES(?,?,'legacy',?,?,?,?,?,?,16,?,?)""",
                (cid, kid, idx, cid, status, kind, parent, _fake_vec("测试").tobytes(), now, now))
    db.init_db()
    db.init_db()
    hits = asyncio.run(retriever.retrieve("测试", [kid], mode="vector", expand_neighbors=True))
    assert [h.chunk_id for h in hits] == ["active"]
    assert hits[0].neighbor_context == ""
    assert client.get(f"/api/kbs/{kid}").json()["embedding_model_id"] == "m-emb"
    with db.db_session() as conn:
        assert conn.execute("SELECT count(*) FROM kb_vec_16").fetchone()[0] == 3


def test_rebuild_conflict_leaves_concurrent_edit_intact(isolated_app, monkeypatch):
    from app import db
    from app.services import model_client, reindex

    client, _ = isolated_app
    kid = client.post("/api/kbs", json={"name": "并发校验"}).json()["id"]
    doc = client.post(f"/api/kbs/{kid}/documents/manual", json={"title": "初稿", "content": "初稿"}).json()
    cid = client.get(f"/api/documents/{doc['id']}/chunks").json()["items"][0]["id"]
    real_embed = model_client.embed_texts_sync

    def race(cfg, texts):
        with db.db_session() as conn:
            conn.execute("UPDATE chunks SET enable_status='disabled',updated_at=? WHERE id=?", (db.utc_now(), cid))
        return real_embed(cfg, texts)

    monkeypatch.setattr(model_client, "embed_texts_sync", race)
    with pytest.raises(ValueError, match="变更"):
        reindex.rebuild(kid)
    with db.db_session() as conn:
        assert conn.execute("SELECT enable_status FROM chunks WHERE id=?", (cid,)).fetchone()[0] == "disabled"
        assert conn.execute("SELECT count(*) FROM kb_vec_16").fetchone()[0] == 1


def test_scope_precedes_topk_and_survives_rewrite(isolated_app):
    from app.pipeline import chat_pipeline as cp
    client, _ = isolated_app
    kid = client.post("/api/kbs", json={"name": "通知库"}).json()["id"]
    ids = []
    for school, cohort in [("岭南大学", "2031"), ("滨江大学", "2031"), ("岭南大学", "2030")]:
        result = client.post(f"/api/kbs/{kid}/documents/manual", json={
            "title": "毕业通知", "content": f"发布机关 {school}党委组织部\n资料范围 {school}{cohort}届毕业生\n\n转接申请交至学院。"
        }).raise_for_status().json()
        ids.append(result["id"])
    def hits(q, mode="hybrid"):
        return client.post("/api/retrieve-test", json={
            "query": q, "kb_ids": [kid], "mode": mode, "embedding_top_k": 1, "vector_threshold": 0,
        }).raise_for_status().json()["hits"]
    question = "请问岭南大学2031届毕业生转接申请交到哪里？"
    for mode in ("keyword", "vector", "hybrid"):
        assert hits(question, mode)[0]["doc_id"] == ids[0]
    assert hits("岭南大学2032届毕业生转接申请") == []
    assert hits("海湾大学2031届毕业生转接申请") == []
    ctx = cp.ChatContext("sid", question, [kid], {}, [])
    with patch.object(cp.model_client, "chat_completion", new_callable=AsyncMock,
                      return_value='{"rewrite_query":"转接申请","intent":"kb_search"}'):
        asyncio.run(cp.plugin_rewrite_and_intent(ctx, {}))
    asyncio.run(cp.plugin_search(ctx))
    assert {ref["doc_id"] for ref in ctx.references} == {ids[0]}
    assert "岭南大学 · 2031届" in cp._build_generation_messages(ctx)[-1]["content"]
    ambiguous = cp.ChatContext("sid", "岭南大学毕业生如何转接？", [kid], {}, [])
    asyncio.run(cp.plugin_search(ambiguous))
    assert "届" in ambiguous.clarification


def test_parent_child_edits_index_rebuild_and_disabled_parents(isolated_app):
    from app import db
    from app.services import reindex
    client, _ = isolated_app
    kid = client.post("/api/kbs", json={"name": "资料", "chunking_config": {
        "enable_parent_child": True, "child_chunk_size": 100, "chunk_size": 600,
    }}).json()["id"]
    text = "材料按项目编号分别登记。" * 12 + "报送时需携带校验凭据。" + "签收后留存副本。" * 12
    did = client.post(f"/api/kbs/{kid}/documents/manual", json={"title": "指南", "content": text}).json()["id"]
    def lookup(q):
        return client.post("/api/retrieve-test", json={"kb_ids": [kid], "query": q, "mode": "keyword"}).json()["hits"]
    def child_count():
        with db.db_session() as conn:
            return conn.execute("SELECT count(*) FROM chunks WHERE doc_id=? AND chunk_type='child'", (did,)).fetchone()[0]
    items = client.get(f"/api/documents/{did}/chunks").json()["items"]
    assert len(items) == 1 and child_count() > 1
    cid = items[0]["id"]
    hits = lookup("校验凭据")
    assert len(hits) == 1 and hits[0]["chunk_id"] == cid and hits[0]["content"] == text
    assert "校验凭据" in hits[0]["matched_passage"]
    client.patch(f"/api/chunks/{cid}", json={"enable_status": "disabled"}).raise_for_status()
    assert not lookup("校验凭据")
    changed = text.replace("校验凭据", "证明原件")
    client.patch(f"/api/chunks/{cid}", json={"content": changed, "enable_status": "enabled"}).raise_for_status()
    assert not lookup("校验凭据")
    assert "证明原件" in lookup("证明原件")[0]["matched_passage"]
    for flag in (False, True):
        client.patch(f"/api/kbs/{kid}", json={"chunking_config": {"enable_parent_child": flag}}).raise_for_status()
        reindex.rebuild(kid)
        assert bool(child_count()) == flag
        assert lookup("证明原件")[0]["chunk_id"] == cid
        assert not lookup("校验凭据")


def test_synonym_switch_and_historical_scope(isolated_app):
    client, _ = isolated_app
    kid = client.post("/api/kbs", json={"name": "办法"}).json()["id"]
    for title in ("工作办法（2011年版）历史资料", "工作办法（2028年版）"):
        client.post(f"/api/kbs/{kid}/documents/manual", json={"title": title, "content": "需办理函调。"})
    def search(query, expand):
        return client.post("/api/retrieve-test", json={
            "kb_ids": [kid], "query": query, "mode": "keyword", "enable_query_expansion": expand,
        }).raise_for_status().json()["hits"]
    assert not search("发函", False)
    assert [h["doc_title"] for h in search("发函", True)] == ["工作办法（2028年版）"]
    assert [h["doc_title"] for h in search("2011年版函调", True)] == ["工作办法（2011年版）历史资料"]
