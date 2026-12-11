"""Knowledge Graph exploration, LLM extraction, and manual entity/relation CRUD endpoints."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from .. import db
from ..schemas import GraphEntityCreate, GraphEntityUpdate, GraphExtractRequest, GraphRelationCreate
from ..services import graph_service

router = APIRouter(tags=["graph"])


def _ensure_kb(kb_id: str) -> None:
    with db.db_session() as conn:
        if not conn.execute("SELECT id FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone():
            raise HTTPException(status_code=404, detail="知识库不存在。")


@router.get("/api/kbs/{kb_id}/graph")
def get_kb_graph(kb_id: str, q: str = "", relation_type: str = ""):
    _ensure_kb(kb_id)
    return graph_service.list_graph(kb_id, q=q, relation_type=relation_type)


@router.post("/api/kbs/{kb_id}/graph/extract")
def extract_kb_graph(kb_id: str, payload: GraphExtractRequest):
    _ensure_kb(kb_id)
    with db.db_session() as conn:
        if payload.doc_ids:
            doc_ids = payload.doc_ids
        else:
            doc_ids = [
                r["id"]
                for r in conn.execute(
                    "SELECT id FROM documents WHERE kb_id = ? AND source_type != 'faq' AND parse_status = 'completed'",
                    (kb_id,),
                ).fetchall()
            ]
    if not doc_ids:
        raise HTTPException(status_code=400, detail="没有可用于抽取知识图谱的已完成文档。")

    total_e = 0
    total_r = 0
    try:
        for did in doc_ids:
            res = graph_service.extract_graph_for_doc_sync(kb_id, did)
            total_e += res["entities"]
            total_r += res["relations"]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"processed_docs": len(doc_ids), "new_entities": total_e, "new_relations": total_r}


@router.post("/api/kbs/{kb_id}/graph/entities")
def create_graph_entity(kb_id: str, payload: GraphEntityCreate):
    _ensure_kb(kb_id)
    try:
        return graph_service.create_entity(kb_id, payload.name, payload.entity_type, payload.description, payload.attributes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/api/graph/entities/{entity_id}")
def get_graph_entity(entity_id: str):
    res = graph_service.get_entity_detail(entity_id)
    if not res:
        raise HTTPException(status_code=404, detail="图谱实体不存在。")
    return res


@router.patch("/api/graph/entities/{entity_id}")
def update_graph_entity(entity_id: str, payload: GraphEntityUpdate):
    res = graph_service.update_entity(entity_id, payload.name, payload.entity_type, payload.description, payload.attributes)
    if not res:
        raise HTTPException(status_code=404, detail="图谱实体不存在。")
    return res


@router.delete("/api/graph/entities/{entity_id}")
def delete_graph_entity(entity_id: str):
    if not graph_service.delete_entity(entity_id):
        raise HTTPException(status_code=404, detail="图谱实体不存在。")
    return {"success": True}


@router.post("/api/kbs/{kb_id}/graph/relations")
def create_graph_relation(kb_id: str, payload: GraphRelationCreate):
    _ensure_kb(kb_id)
    try:
        return graph_service.create_relation(kb_id, payload.source_entity_id, payload.target_entity_id, payload.relation_type, payload.description)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/api/graph/relations/{relation_id}")
def delete_graph_relation(relation_id: str):
    if not graph_service.delete_relation(relation_id):
        raise HTTPException(status_code=404, detail="图谱关系不存在。")
    return {"success": True}
