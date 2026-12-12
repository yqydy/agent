"""Unified OpenAI-compatible Chat, Embedding, Rerank, and VLM client."""
from __future__ import annotations

import base64
import json
import re
import time
from contextlib import asynccontextmanager, contextmanager
from typing import Any, AsyncIterator

import httpx
import numpy as np


_async_pool: httpx.AsyncClient | None = None
_sync_pool: httpx.Client | None = None


@asynccontextmanager
async def connection_pools():
    """One application lifespan owns the pools. Credentials and timeouts stay per request."""
    global _sync_pool, _async_pool
    limits = httpx.Limits(max_connections=32, max_keepalive_connections=12, keepalive_expiry=60)
    with httpx.Client(limits=limits) as sync_client:
        async with httpx.AsyncClient(limits=limits) as async_client:
            _sync_pool, _async_pool = sync_client, async_client
            try:
                yield
            finally:
                _sync_pool = _async_pool = None


@asynccontextmanager
async def async_client():
    if _async_pool is not None:
        yield _async_pool
    else:
        async with httpx.AsyncClient() as client:
            yield client


@contextmanager
def _sync_client():
    if _sync_pool is not None:
        yield _sync_pool
    else:
        with httpx.Client() as client:
            yield client


def _clean_base_url(base_url: str) -> str:
    return (base_url or "").strip().rstrip("/")


def _endpoint(base_url: str, suffix: str) -> str:
    clean = _clean_base_url(base_url)
    if clean.endswith(suffix):
        return clean
    return f"{clean}{suffix}"


def _auth_headers(api_key: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if api_key and api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    return headers


def _extract_error_detail(resp: httpx.Response) -> str:
    try:
        data = resp.json()
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict):
                return str(err.get("message") or err)
            if err:
                return str(err)
            if data.get("message"):
                return str(data["message"])
    except Exception:
        pass
    return resp.text[:300] or f"HTTP {resp.status_code}"


class ThinkStreamSplitter:
    """Split inline <think>...</think> blocks cleanly across streamed delta chunks."""

    def __init__(self) -> None:
        self.in_think = False
        self.buf = ""

    def feed(self, text: str) -> list[dict[str, str]]:
        events: list[dict[str, str]] = []
        if not text:
            return events
        self.buf += text
        while self.buf:
            if not self.in_think:
                idx = self.buf.find("<think>")
                if idx != -1:
                    if idx > 0:
                        events.append({"type": "delta", "content": self.buf[:idx]})
                    self.buf = self.buf[idx + len("<think>") :]
                    self.in_think = True
                    continue
                # Hold back partial "<think>" prefix if at end of buffer
                hold = _partial_tag_prefix_len(self.buf, "<think>")
                emit_len = len(self.buf) - hold
                if emit_len > 0:
                    events.append({"type": "delta", "content": self.buf[:emit_len]})
                    self.buf = self.buf[emit_len:]
                break
            else:
                idx = self.buf.find("</think>")
                if idx != -1:
                    if idx > 0:
                        events.append({"type": "thinking", "content": self.buf[:idx]})
                    self.buf = self.buf[idx + len("</think>") :]
                    self.in_think = False
                    continue
                hold = _partial_tag_prefix_len(self.buf, "</think>")
                emit_len = len(self.buf) - hold
                if emit_len > 0:
                    events.append({"type": "thinking", "content": self.buf[:emit_len]})
                    self.buf = self.buf[emit_len:]
                break
        return events

    def flush(self) -> list[dict[str, str]]:
        if not self.buf:
            return []
        ev_type = "thinking" if self.in_think else "delta"
        out = [{"type": ev_type, "content": self.buf}]
        self.buf = ""
        return out


def _partial_tag_prefix_len(buf: str, tag: str) -> int:
    max_check = min(len(buf), len(tag) - 1)
    for k in range(max_check, 0, -1):
        if buf.endswith(tag[:k]):
            return k
    return 0


async def embed_texts(
    model_cfg: dict[str, Any],
    texts: list[str],
    timeout: float = 60.0,
) -> np.ndarray:
    """Embed a list of strings into L2-normalized float32 vectors."""
    if not texts:
        return np.zeros((0, 0), dtype=np.float32)
    url = _endpoint(model_cfg["base_url"], "/embeddings")
    headers = _auth_headers(model_cfg.get("api_key", ""))
    all_vecs: list[list[float]] = []
    batch_size = 16
    async with async_client() as client:
        for i in range(0, len(texts), batch_size):
            batch = [t[:8000] if t else " " for t in texts[i : i + batch_size]]
            resp = await client.post(
                url,
                headers=headers, timeout=timeout,
                json={"model": model_cfg["model_name"], "input": batch},
            )
            if resp.status_code >= 400:
                raise ValueError(f"Embedding 请求失败（HTTP {resp.status_code}）：{_extract_error_detail(resp)}")
            payload = resp.json()
            data = sorted(payload.get("data") or [], key=lambda x: x.get("index", 0))
            if len(data) != len(batch):
                raise ValueError("Embedding 接口返回向量数量不匹配。")
            for row in data:
                all_vecs.append(row["embedding"])
    arr = np.asarray(all_vecs, dtype=np.float32)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms = np.where(norms == 0, 1.0, norms)
    return arr / norms


def embed_texts_sync(model_cfg: dict[str, Any], texts: list[str], timeout: float = 60.0) -> np.ndarray:
    """Synchronous embedding helper for background ingestion workers."""
    if not texts:
        return np.zeros((0, 0), dtype=np.float32)
    url = _endpoint(model_cfg["base_url"], "/embeddings")
    headers = _auth_headers(model_cfg.get("api_key", ""))
    all_vecs: list[list[float]] = []
    batch_size = 16
    with _sync_client() as client:
        for i in range(0, len(texts), batch_size):
            batch = [t[:8000] if t else " " for t in texts[i : i + batch_size]]
            resp = client.post(
                url,
                headers=headers, timeout=timeout,
                json={"model": model_cfg["model_name"], "input": batch},
            )
            if resp.status_code >= 400:
                raise ValueError(f"Embedding 请求失败（HTTP {resp.status_code}）：{_extract_error_detail(resp)}")
            payload = resp.json()
            data = sorted(payload.get("data") or [], key=lambda x: x.get("index", 0))
            if len(data) != len(batch):
                raise ValueError("Embedding 接口返回向量数量不匹配。")
            for row in data:
                all_vecs.append(row["embedding"])
    arr = np.asarray(all_vecs, dtype=np.float32)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms = np.where(norms == 0, 1.0, norms)
    return arr / norms


async def chat_completion(
    model_cfg: dict[str, Any],
    messages: list[dict[str, Any]],
    temperature: float = 0.2,
    max_tokens: int = 2048,
    timeout: float = 90.0,
) -> str:
    """Non-streaming chat completion helper."""
    url = _endpoint(model_cfg["base_url"], "/chat/completions")
    headers = _auth_headers(model_cfg.get("api_key", ""))
    async with async_client() as client:
        resp = await client.post(
            url,
            headers=headers, timeout=timeout,
            json={
                "model": model_cfg["model_name"],
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": False,
            },
        )
        if resp.status_code >= 400:
            raise ValueError(f"对话模型调用失败（HTTP {resp.status_code}）：{_extract_error_detail(resp)}")
        payload = resp.json()
        choice = (payload.get("choices") or [{}])[0]
        content = (choice.get("message") or {}).get("content") or ""
        return str(content)


def chat_completion_sync(
    model_cfg: dict[str, Any],
    messages: list[dict[str, Any]],
    temperature: float = 0.2,
    max_tokens: int = 1024,
    timeout: float = 90.0,
) -> str:
    """Synchronous chat completion helper for background ingestion tasks."""
    url = _endpoint(model_cfg["base_url"], "/chat/completions")
    headers = _auth_headers(model_cfg.get("api_key", ""))
    with _sync_client() as client:
        resp = client.post(
            url,
            headers=headers, timeout=timeout,
            json={
                "model": model_cfg["model_name"],
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": False,
            },
        )
        if resp.status_code >= 400:
            raise ValueError(f"模型调用失败（HTTP {resp.status_code}）：{_extract_error_detail(resp)}")
        payload = resp.json()
        choice = (payload.get("choices") or [{}])[0]
        return str((choice.get("message") or {}).get("content") or "")


async def chat_completion_stream(
    model_cfg: dict[str, Any],
    messages: list[dict[str, Any]],
    temperature: float = 0.3,
    max_tokens: int = 8192,
    timeout: float = 180.0,
) -> AsyncIterator[dict[str, str]]:
    """Stream chat completion chunks, separating reasoning_content and <think> tags."""
    url = _endpoint(model_cfg["base_url"], "/chat/completions")
    headers = _auth_headers(model_cfg.get("api_key", ""))
    splitter = ThinkStreamSplitter()
    async with async_client() as client:
        async with client.stream(
            "POST",
            url,
            headers=headers, timeout=timeout,
            json={
                "model": model_cfg["model_name"],
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": True,
            },
        ) as resp:
            if resp.status_code >= 400:
                raw = await resp.aread()
                msg = raw.decode("utf-8", errors="ignore")[:300]
                raise ValueError(f"对话模型调用失败（HTTP {resp.status_code}）：{msg}")
            async for line in resp.aiter_lines():
                if not line:
                    continue
                if line.startswith(":"):
                    continue
                if line.startswith("data:"):
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                    except Exception:
                        continue
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    reasoning = delta.get("reasoning_content")
                    if isinstance(reasoning, str) and reasoning:
                        yield {"type": "thinking", "content": reasoning}
                    content = delta.get("content")
                    if isinstance(content, str) and content:
                        for ev in splitter.feed(content):
                            yield ev
    for ev in splitter.flush():
        yield ev


async def rerank_documents(
    model_cfg: dict[str, Any],
    query: str,
    documents: list[str],
    top_n: int,
    timeout: float = 45.0,
) -> list[dict[str, Any]]:
    """Call standard /rerank endpoint (SiliconFlow, Jina, Cohere, vLLM, Xinference)."""
    if not documents:
        return []
    url = _endpoint(model_cfg["base_url"], "/rerank")
    headers = _auth_headers(model_cfg.get("api_key", ""))
    payload = {
        "model": model_cfg["model_name"],
        "query": query,
        "documents": documents,
        "top_n": min(top_n, len(documents)),
        "return_documents": False,
    }
    async with async_client() as client:
        resp = await client.post(url, headers=headers, json=payload, timeout=timeout)
        if resp.status_code >= 400:
            raise ValueError(f"Rerank 模型调用失败（HTTP {resp.status_code}）：{_extract_error_detail(resp)}")
        data = resp.json()
    rows = data.get("results") or data.get("data") or []
    out: list[dict[str, Any]] = []
    for row in rows:
        if isinstance(row, dict) and "index" in row:
            score = row.get("relevance_score", row.get("score", 0.0))
            out.append({"index": int(row["index"]), "score": float(score)})
    out.sort(key=lambda x: x["score"], reverse=True)
    return out


def vlm_ocr_image_sync(
    model_cfg: dict[str, Any],
    image_bytes: bytes,
    mime_type: str = "image/png",
    timeout: float = 90.0,
) -> str:
    """Use an OpenAI-compatible Vision model to extract all text and structure from an image."""
    b64 = base64.b64encode(image_bytes).decode("ascii")
    messages = [
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": (
                        "请完整、准确地识别并提取图片中的全部文字、标题、表格和关键结构信息，"
                        "按阅读顺序输出纯文本或 Markdown 表格，不要添加额外解释或编造内容。"
                    ),
                },
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime_type};base64,{b64}"},
                },
            ],
        }
    ]
    return chat_completion_sync(model_cfg, messages, temperature=0.1, max_tokens=2048, timeout=timeout).strip()


async def test_model_connection(
    model_type: str,
    base_url: str,
    model_name: str,
    api_key: str,
) -> dict[str, Any]:
    """Verify connectivity and return latency/dimension details."""
    t0 = time.perf_counter()
    cfg = {"base_url": base_url, "model_name": model_name, "api_key": api_key}
    if model_type == "embedding":
        vecs = await embed_texts(cfg, ["高校党建知识库连通性测试"], timeout=25.0)
        ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": True, "latency_ms": ms, "dimension": int(vecs.shape[1]), "detail": f"向量维度 {vecs.shape[1]}"}
    if model_type == "rerank":
        res = await rerank_documents(cfg, "发展党员流程", ["发展党员工作流程包括申请入党、入党积极分子培养等阶段", "今日天气晴朗"], top_n=2, timeout=25.0)
        ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": True, "latency_ms": ms, "detail": f"返回 {len(res)} 条重排评分"}
    if model_type in ("chat", "vlm"):
        reply = await chat_completion(
            cfg,
            [{"role": "user", "content": "请回复“连接成功”四个字。"}],
            temperature=0.0,
            max_tokens=32,
            timeout=25.0,
        )
        ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": True, "latency_ms": ms, "detail": f"响应：{reply.strip()[:80]}"}
    raise ValueError(f"不支持的模型类型：{model_type}")
