"""Chat sessions, temporary attachments, and SSE streaming Q&A endpoints."""
from __future__ import annotations

import json
import mimetypes
import uuid
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from .. import config, db
from ..parsers import document_parser
from ..pipeline.chat_pipeline import (
    PROMPT_TEMPLATES,
    ChatContext,
    maybe_generate_session_title,
    run_chat_pipeline_stream,
)
from ..schemas import ChatRequest, SessionCreate, SessionUpdate

router = APIRouter(prefix="/api", tags=["chat"])

# In-memory store for transient per-turn chat attachments
_TEMP_ATTACHMENTS: dict[str, dict] = {}


def _serialize_session(row) -> dict:
    d = dict(row)
    return {
        "id": d["id"],
        "title": d["title"],
        "kb_ids": db.json_loads_safe(d["kb_ids_json"], []),
        "settings": {**config.DEFAULT_SESSION_SETTINGS, **db.json_loads_safe(d["settings_json"], {})},
        "is_pinned": bool(d["is_pinned"]),
        "pinned_at": d["pinned_at"],
        "created_at": d["created_at"],
        "updated_at": d["updated_at"],
    }


def _serialize_message(row) -> dict:
    d = dict(row)
    return {
        "id": d["id"],
        "session_id": d["session_id"],
        "role": d["role"],
        "content": d["content"],
        "reasoning_content": d["reasoning_content"],
        "references": db.json_loads_safe(d["references_json"], []),
        "attachments": db.json_loads_safe(d["attachments_json"], []),
        "rewritten_query": d["rewritten_query"],
        "intent": d["intent"],
        "is_fallback": bool(d["is_fallback"]),
        "status": d["status"],
        "created_at": d["created_at"],
    }


@router.get("/prompt-templates")
def list_prompt_templates():
    return [{"id": k, "name": v["name"]} for k, v in PROMPT_TEMPLATES.items()]


@router.post("/chat/attachments")
async def upload_chat_attachment(file: UploadFile = File(...)):
    name = Path(file.filename or "attachment.txt").name
    ext = Path(name).suffix.lower()
    if ext not in config.SUPPORTED_UPLOAD_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"不支持的附件格式：{name}")
    raw = await file.read()
    if not raw or len(raw) > 25 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="附件为空或超过 25MB 限制。")
    aid = str(uuid.uuid4())
    temp_path = config.IMAGE_DIR / f"chat_{aid}{ext}"
    temp_path.write_bytes(raw)
    try:
        with db.db_session() as conn:
            vlm_row = conn.execute("SELECT * FROM models WHERE type = 'vlm' ORDER BY is_default DESC LIMIT 1").fetchone()
            vlm_cfg = dict(vlm_row) if vlm_row else None
        ocr_engine = "rapidocr"
        if ext in config.IMAGE_EXTENSIONS and vlm_cfg:
            # Prefer rapidocr for fast offline OCR, fallback to VLM only if rapidocr fails/empty
            pass
        segments, _ = document_parser.parse_file(temp_path, ext, ocr_engine=ocr_engine, vlm_model_cfg=vlm_cfg)
        extracted = "\n\n".join(s.text for s in segments).strip()
    finally:
        temp_path.unlink(missing_ok=True)
    _TEMP_ATTACHMENTS[aid] = {"id": aid, "name": name, "ext": ext, "text": extracted[:12000]}
    return {"id": aid, "name": name, "preview": extracted[:300]}


@router.get("/sessions")
def list_sessions():
    with db.db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM sessions ORDER BY is_pinned DESC, COALESCE(pinned_at, updated_at) DESC, updated_at DESC"
        ).fetchall()
        return [_serialize_session(r) for r in rows]


@router.post("/sessions")
def create_session(payload: SessionCreate):
    sid = str(uuid.uuid4())
    now = db.utc_now()
    merged_settings = {**config.DEFAULT_SESSION_SETTINGS, **payload.settings.model_dump()}
    with db.db_session() as conn:
        conn.execute(
            "INSERT INTO sessions (id, title, kb_ids_json, settings_json, is_pinned, created_at, updated_at) VALUES (?, ?, ?, ?, 0, ?, ?)",
            (sid, payload.title.strip() or "新对话", json.dumps(payload.kb_ids), json.dumps(merged_settings, ensure_ascii=False), now, now),
        )
        row = conn.execute("SELECT * FROM sessions WHERE id = ?", (sid,)).fetchone()
        return _serialize_session(row)


@router.get("/sessions/{session_id}")
def get_session(session_id: str):
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="会话不存在。")
        msgs = conn.execute(
            "SELECT * FROM messages WHERE session_id = ? ORDER BY created_at ASC",
            (session_id,),
        ).fetchall()
        out = _serialize_session(row)
        out["messages"] = [_serialize_message(m) for m in msgs]
        return out


@router.patch("/sessions/{session_id}")
def update_session(session_id: str, payload: SessionUpdate):
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="会话不存在。")
        cur = dict(row)
        title = payload.title.strip() if payload.title is not None else cur["title"]
        kb_ids_json = json.dumps(payload.kb_ids) if payload.kb_ids is not None else cur["kb_ids_json"]
        if payload.settings is not None:
            merged = {**config.DEFAULT_SESSION_SETTINGS, **db.json_loads_safe(cur["settings_json"], {}), **payload.settings}
            settings_json = json.dumps(merged, ensure_ascii=False)
        else:
            settings_json = cur["settings_json"]
        is_pinned = (1 if payload.is_pinned else 0) if payload.is_pinned is not None else cur["is_pinned"]
        pinned_at = db.utc_now() if (payload.is_pinned is True and not cur["is_pinned"]) else (None if payload.is_pinned is False else cur["pinned_at"])
        conn.execute(
            "UPDATE sessions SET title = ?, kb_ids_json = ?, settings_json = ?, is_pinned = ?, pinned_at = ?, updated_at = ? WHERE id = ?",
            (title, kb_ids_json, settings_json, is_pinned, pinned_at, db.utc_now(), session_id),
        )
        updated = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return _serialize_session(updated)


@router.delete("/sessions/{session_id}")
def delete_session(session_id: str):
    with db.db_session() as conn:
        if not conn.execute("SELECT id FROM sessions WHERE id = ?", (session_id,)).fetchone():
            raise HTTPException(status_code=404, detail="会话不存在。")
        conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
    return {"success": True}


@router.post("/sessions/{session_id}/chat")
async def chat_stream(session_id: str, payload: ChatRequest):
    with db.db_session() as conn:
        srow = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not srow:
            raise HTTPException(status_code=404, detail="会话不存在。")
        session_obj = _serialize_session(srow)
        hist_rows = conn.execute(
            "SELECT role, content, status FROM messages WHERE session_id = ? AND status = 'completed' ORDER BY created_at ASC",
            (session_id,),
        ).fetchall()
        chat_cfg_row = conn.execute("SELECT * FROM models WHERE type = 'chat' ORDER BY is_default DESC, updated_at DESC LIMIT 1").fetchone()
        chat_cfg = dict(chat_cfg_row) if chat_cfg_row else None

    kb_ids = payload.kb_ids if payload.kb_ids is not None else session_obj["kb_ids"]
    merged_settings = {**session_obj["settings"], **(payload.settings or {})}

    attachments = []
    for aid in payload.attachment_ids:
        att = _TEMP_ATTACHMENTS.pop(aid, None)
        if att:
            attachments.append(att)

    # Save session kb_ids/settings and user message
    user_msg_id = str(uuid.uuid4())
    now = db.utc_now()
    with db.db_session() as conn:
        conn.execute(
            "UPDATE sessions SET kb_ids_json = ?, settings_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(kb_ids), json.dumps(merged_settings, ensure_ascii=False), now, session_id),
        )
        conn.execute(
            """
            INSERT INTO messages (id, session_id, role, content, attachments_json, status, created_at)
            VALUES (?, ?, 'user', ?, ?, 'completed', ?)
            """,
            (
                user_msg_id,
                session_id,
                payload.query.strip(),
                json.dumps([{"id": a["id"], "name": a["name"]} for a in attachments], ensure_ascii=False),
                now,
            ),
        )

    history = [{"role": r["role"], "content": r["content"]} for r in hist_rows if r["role"] in ("user", "assistant")]
    is_first_turn = len(history) == 0 and session_obj["title"] == "新对话"
    ctx = ChatContext(
        session_id=session_id,
        user_query=payload.query.strip(),
        kb_ids=kb_ids,
        settings=merged_settings,
        history=history,
        attachments=attachments,
    )

    def sse_pack(event: str, data: dict) -> str:
        return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    async def event_generator():
        asst_id = str(uuid.uuid4())
        try:
            async for ev in run_chat_pipeline_stream(ctx):
                if ev["event"] == "error":
                    msg_err = ev["data"].get("message", "回答失败")
                    with db.db_session() as conn:
                        conn.execute(
                            "INSERT INTO messages (id, session_id, role, content, status, created_at) VALUES (?, ?, 'assistant', ?, 'failed', ?)",
                            (asst_id, session_id, msg_err, db.utc_now()),
                        )
                    yield sse_pack("error", ev["data"])
                    return
                if ev["event"] == "done":
                    with db.db_session() as conn:
                        conn.execute(
                            """
                            INSERT INTO messages (
                                id, session_id, role, content, reasoning_content, references_json,
                                rewritten_query, intent, is_fallback, status, created_at
                            ) VALUES (?, ?, 'assistant', ?, ?, ?, ?, ?, ?, 'completed', ?)
                            """,
                            (
                                asst_id,
                                session_id,
                                ctx.answer_text,
                                ctx.thinking_text,
                                json.dumps(ctx.references, ensure_ascii=False),
                                ctx.rewritten_query,
                                ctx.intent,
                                1 if ctx.used_web_fallback else 0,
                                db.utc_now(),
                            ),
                        )
                    new_title = session_obj["title"]
                    if is_first_turn and chat_cfg:
                        new_title = await maybe_generate_session_title(session_id, chat_cfg, ctx.user_query)
                    elif is_first_turn:
                        new_title = ctx.user_query.splitlines()[0][:24] or "新对话"
                        with db.db_session() as conn:
                            conn.execute("UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?", (new_title, db.utc_now(), session_id))
                    done_data = {**ev["data"], "message_id": asst_id, "session_title": new_title}
                    yield sse_pack("done", done_data)
                    return
                yield sse_pack(ev["event"], ev["data"])
        except Exception as exc:
            err_text = str(exc) or "生成回答时发生异常。"
            with db.db_session() as conn:
                conn.execute(
                    "INSERT INTO messages (id, session_id, role, content, status, created_at) VALUES (?, ?, 'assistant', ?, 'failed', ?)",
                    (asst_id, session_id, err_text, db.utc_now()),
                )
            yield sse_pack("error", {"message": err_text})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream; charset=utf-8",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
