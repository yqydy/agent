"""Model management CRUD and live connection testing."""
from __future__ import annotations

import uuid
from fastapi import APIRouter, HTTPException

from .. import db
from ..schemas import ModelCreate, ModelTestRequest, ModelUpdate
from ..services import model_client

router = APIRouter(prefix="/api/models", tags=["models"])


def _serialize_model(row) -> dict:
    d = dict(row)
    key = d.pop("api_key", "") or ""
    d["has_key"] = bool(key.strip())
    d["is_default"] = bool(d.get("is_default"))
    return d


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
            INSERT INTO models (id, name, type, base_url, model_name, api_key, dimension, is_default, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                mid,
                payload.name.strip(),
                payload.type,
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
        base_url = payload.base_url.strip().rstrip("/") if payload.base_url is not None else cur["base_url"]
        model_name = payload.model_name.strip() if payload.model_name is not None else cur["model_name"]
        api_key = payload.api_key.strip() if (payload.api_key is not None and payload.api_key.strip()) else cur["api_key"]
        dimension = payload.dimension if payload.dimension is not None else cur["dimension"]
        is_default = (1 if payload.is_default else 0) if payload.is_default is not None else cur["is_default"]
        if is_default:
            conn.execute("UPDATE models SET is_default = 0 WHERE type = ?", (cur["type"],))
        conn.execute(
            """
            UPDATE models
            SET name = ?, base_url = ?, model_name = ?, api_key = ?, dimension = ?, is_default = ?, updated_at = ?
            WHERE id = ?
            """,
            (name, base_url, model_name, api_key, dimension, is_default, db.utc_now(), model_id),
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
        was_default = bool(row["is_default"])
        conn.execute("DELETE FROM models WHERE id = ?", (model_id,))
        if was_default:
            nxt = conn.execute("SELECT id FROM models WHERE type = ? ORDER BY created_at DESC LIMIT 1", (mtype,)).fetchone()
            if nxt:
                conn.execute("UPDATE models SET is_default = 1 WHERE id = ?", (nxt["id"],))
    return {"success": True}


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
        return await model_client.test_model_connection(payload.type, base_url, model_name, api_key)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc) or "模型连通测试失败。")
