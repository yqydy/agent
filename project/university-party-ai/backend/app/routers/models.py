"""Model management CRUD, provider presets, remote/Ollama model discovery, and connection testing."""
from __future__ import annotations

import uuid
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException

from .. import db
from ..schemas import ModelCreate, ModelFetchRemoteRequest, ModelTestRequest, ModelUpdate
from ..services import embedding, model_client

router = APIRouter(prefix="/api/models", tags=["models"])

PROVIDER_PRESETS: list[dict] = [
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "source": "remote",
        "base_url": "https://api.deepseek.com/v1",
        "requires_key": True,
        "models": {
            "chat": ["deepseek-chat", "deepseek-reasoner"],
            "embedding": [],
            "rerank": [],
            "vlm": [],
        },
    },
    {
        "id": "dashscope",
        "name": "阿里云百炼 (DashScope)",
        "source": "remote",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "requires_key": True,
        "models": {
            "chat": ["qwen-plus", "qwen-max", "qwen-turbo"],
            "embedding": ["text-embedding-v3", "text-embedding-v4"],
            "rerank": ["gte-rerank-v2"],
            "vlm": ["qwen-vl-max", "qwen2.5-vl-72b-instruct"],
        },
    },
    {
        "id": "siliconflow",
        "name": "硅基流动 (SiliconFlow)",
        "source": "remote",
        "base_url": "https://api.siliconflow.cn/v1",
        "requires_key": True,
        "models": {
            "chat": ["Qwen/Qwen2.5-72B-Instruct", "deepseek-ai/DeepSeek-V3"],
            "embedding": ["BAAI/bge-m3", "BAAI/bge-large-zh-v1.5"],
            "rerank": ["BAAI/bge-reranker-v2-m3"],
            "vlm": ["Qwen/Qwen2.5-VL-72B-Instruct"],
        },
    },
    {
        "id": "zhipu",
        "name": "智谱 AI (GLM)",
        "source": "remote",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "requires_key": True,
        "models": {
            "chat": ["glm-4-plus", "glm-4-flash"],
            "embedding": ["embedding-3"],
            "rerank": ["rerank"],
            "vlm": ["glm-4v-plus"],
        },
    },
    {
        "id": "volcengine",
        "name": "火山引擎 (方舟 Ark)",
        "source": "remote",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "requires_key": True,
        "models": {
            "chat": ["doubao-1-5-pro-32k-250115"],
            "embedding": ["doubao-embedding-text-240715"],
            "rerank": [],
            "vlm": ["doubao-1-5-vision-pro-32k-250115"],
        },
    },
    {
        "id": "openai",
        "name": "OpenAI / 兼容网关",
        "source": "remote",
        "base_url": "https://api.openai.com/v1",
        "requires_key": True,
        "models": {
            "chat": ["gpt-4o-mini", "gpt-4o"],
            "embedding": ["text-embedding-3-small", "text-embedding-3-large"],
            "rerank": [],
            "vlm": ["gpt-4o"],
        },
    },
    {
        "id": "ollama",
        "name": "本机 / 内网 Ollama",
        "source": "local",
        "base_url": "http://127.0.0.1:11434/v1",
        "requires_key": False,
        "models": {
            "chat": ["qwen2.5:7b", "qwen3:8b", "deepseek-r1:7b"],
            "embedding": ["bge-m3", "nomic-embed-text"],
            "rerank": [],
            "vlm": ["qwen2.5vl:7b"],
        },
    },
    {
        "id": "custom",
        "name": "自定义接口",
        "source": "remote",
        "base_url": "",
        "requires_key": True,
        "models": {"chat": [], "embedding": [], "rerank": [], "vlm": []},
    },
]


def _serialize_model(row) -> dict:
    d = dict(row)
    key = d.pop("api_key", "") or ""
    d["has_key"] = bool(key.strip())
    d["is_default"] = bool(d.get("is_default"))
    d["provider"] = d.get("provider") or "custom"
    d["source"] = d.get("source") or "remote"
    d["verified_at"] = d.get("verified_at") or ""
    return d


@router.get("/providers")
def list_provider_presets():
    return PROVIDER_PRESETS


@router.get("")
def list_models(type: str | None = None):
    with db.db_session() as conn:
        if type:
            rows = conn.execute(
                "SELECT * FROM models WHERE type = ? ORDER BY is_default DESC, created_at DESC",
                (type,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM models ORDER BY type, is_default DESC, created_at DESC").fetchall()
    return [_serialize_model(r) for r in rows]


@router.post("")
def create_model(payload: ModelCreate):
    mid = str(uuid.uuid4())
    now = db.utc_now()
    with db.db_session() as conn:
        existing_cnt = conn.execute("SELECT COUNT(*) FROM models WHERE type = ?", (payload.type,)).fetchone()[0]
        is_def = 1 if (payload.is_default or existing_cnt == 0) else 0
        if is_def:
            conn.execute("UPDATE models SET is_default = 0 WHERE type = ?", (payload.type,))
        conn.execute(
            """
            INSERT INTO models (
                id, name, type, provider, source, base_url, model_name, api_key,
                dimension, verified_at, is_default, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?)
            """,
            (
                mid,
                payload.name.strip(),
                payload.type,
                payload.provider.strip() or "custom",
                payload.source,
                payload.base_url.strip().rstrip("/"),
                payload.model_name.strip(),
                payload.api_key.strip(),
                payload.dimension,
                is_def,
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM models WHERE id = ?", (mid,)).fetchone()
    return _serialize_model(row)


@router.patch("/{model_id}")
def update_model(model_id: str, payload: ModelUpdate):
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM models WHERE id = ?", (model_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="模型不存在。")
        cur = dict(row)
        name = payload.name.strip() if payload.name is not None else cur["name"]
        provider = payload.provider.strip() if payload.provider is not None else cur.get("provider", "custom")
        source = payload.source if payload.source is not None else cur.get("source", "remote")
        base_url = payload.base_url.strip().rstrip("/") if payload.base_url is not None else cur["base_url"]
        model_name = payload.model_name.strip() if payload.model_name is not None else cur["model_name"]
        api_key = payload.api_key.strip() if (payload.api_key is not None and payload.api_key.strip()) else cur["api_key"]
        dimension = payload.dimension if payload.dimension is not None else cur["dimension"]
        is_default = (1 if payload.is_default else 0) if payload.is_default is not None else cur["is_default"]
        if cur["type"] == "embedding" and (base_url, model_name, dimension) != embedding.identity(cur):
            embedding.check_model_change(conn, model_id)
        if is_default:
            conn.execute("UPDATE models SET is_default = 0 WHERE type = ?", (cur["type"],))
        conn.execute(
            """
            UPDATE models
            SET name = ?, provider = ?, source = ?, base_url = ?, model_name = ?,
                api_key = ?, dimension = ?, is_default = ?, updated_at = ?
            WHERE id = ?
            """,
            (name, provider, source, base_url, model_name, api_key, dimension, is_default, db.utc_now(), model_id),
        )
        updated = conn.execute("SELECT * FROM models WHERE id = ?", (model_id,)).fetchone()
    return _serialize_model(updated)


@router.delete("/{model_id}")
def delete_model(model_id: str):
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM models WHERE id = ?", (model_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="模型不存在。")
        mtype = row["type"]
        if mtype == "embedding":
            embedding.check_model_change(conn, model_id)
        was_default = bool(row["is_default"])
        conn.execute("DELETE FROM models WHERE id = ?", (model_id,))
        if was_default:
            nxt = conn.execute("SELECT id FROM models WHERE type = ? ORDER BY created_at DESC LIMIT 1", (mtype,)).fetchone()
            if nxt:
                conn.execute("UPDATE models SET is_default = 1 WHERE id = ?", (nxt["id"],))
    return {"success": True}


@router.post("/fetch-remote")
async def fetch_remote_models(payload: ModelFetchRemoteRequest):
    """Discover available models from Ollama (/api/tags) or OpenAI-compatible (/models) endpoints."""
    base_url = payload.base_url.strip().rstrip("/")
    api_key = payload.api_key.strip()
    if payload.model_id and not api_key:
        with db.db_session() as conn:
            row = conn.execute("SELECT api_key FROM models WHERE id = ?", (payload.model_id,)).fetchone()
            if row:
                api_key = row["api_key"]

    parsed = urlsplit(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status_code=400, detail="请输入有效的 Base URL。")

    is_ollama = payload.source == "local" or ":11434" in base_url
    try:
        async with model_client.async_client() as client:
            if is_ollama:
                root = f"{parsed.scheme}://{parsed.netloc}"
                resp = await client.get(f"{root}/api/tags", timeout=12.0)
                if resp.status_code < 400:
                    data = resp.json()
                    models = [str(m.get("name")) for m in (data.get("models") or []) if m.get("name")]
                    return {"models": sorted(set(models)), "source": "ollama"}
            headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
            models_url = base_url if base_url.endswith("/models") else f"{base_url}/models"
            resp = await client.get(models_url, headers=headers, timeout=12.0)
            if resp.status_code >= 400:
                raise HTTPException(status_code=400, detail=f"拉取模型列表失败（HTTP {resp.status_code}）。")
            data = resp.json()
            rows = data.get("data") if isinstance(data, dict) else []
            models = [str(m.get("id")) for m in (rows or []) if isinstance(m, dict) and m.get("id")]
            return {"models": sorted(set(models)), "source": "openai"}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"无法连接服务拉取模型列表：{exc}") from exc


@router.post("/test")
async def test_model(payload: ModelTestRequest):
    base_url = payload.base_url.strip()
    model_name = payload.model_name.strip()
    api_key = payload.api_key.strip()
    if payload.id:
        with db.db_session() as conn:
            row = conn.execute("SELECT * FROM models WHERE id = ?", (payload.id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="模型不存在。")
            if not base_url:
                base_url = row["base_url"]
            if not model_name:
                model_name = row["model_name"]
            if not api_key:
                api_key = row["api_key"]
    if not base_url or not model_name:
        raise HTTPException(status_code=400, detail="请填写 Base URL 和模型名称。")
    try:
        res = await model_client.test_model_connection(payload.type, base_url, model_name, api_key)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc) or "模型连通测试失败。")

    if payload.id and res.get("ok"):
        with db.db_session() as conn:
            if (payload.type, base_url.rstrip("/"), model_name) != (row["type"], row["base_url"].rstrip("/"), row["model_name"]):
                return res
            if res.get("dimension"):
                if row["dimension"] and int(res["dimension"]) != row["dimension"]:
                    embedding.check_model_change(conn, payload.id)
                conn.execute(
                    "UPDATE models SET verified_at = ?, dimension = ?, updated_at = ? WHERE id = ?",
                    (db.utc_now(), int(res["dimension"]), db.utc_now(), payload.id),
                )
            else:
                conn.execute(
                    "UPDATE models SET verified_at = ?, updated_at = ? WHERE id = ?",
                    (db.utc_now(), db.utc_now(), payload.id),
                )
    return res
