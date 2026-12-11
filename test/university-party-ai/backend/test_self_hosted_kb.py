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
