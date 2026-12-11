"""Wiki folders, pages, revisions/rollback, graph, health issues, and AI compile endpoints."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from .. import db
from ..schemas import (
    WikiCompileRequest,
    WikiFixIssueRequest,
    WikiFolderCreate,
    WikiFolderUpdate,
    WikiPageCreate,
    WikiPageUpdate,
    WikiRollbackRequest,
)
from ..services import wiki_service

router = APIRouter(tags=["wiki"])


def _ensure_kb(kb_id: str) -> None:
    with db.db_session() as conn:
        if not conn.execute("SELECT id FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone():
            raise HTTPException(status_code=404, detail="知识库不存在。")


@router.get("/api/kbs/{kb_id}/wiki/folders")
def list_wiki_folders(kb_id: str):
    _ensure_kb(kb_id)
    return wiki_service.list_folders(kb_id)


@router.post("/api/kbs/{kb_id}/wiki/folders")
def create_wiki_folder(kb_id: str, payload: WikiFolderCreate):
    _ensure_kb(kb_id)
    return wiki_service.create_folder(kb_id, payload.name, payload.parent_id, payload.sort_order)


@router.patch("/api/wiki/folders/{folder_id}")
def update_wiki_folder(folder_id: str, payload: WikiFolderUpdate):
    res = wiki_service.update_folder(folder_id, payload.name, payload.parent_id, payload.sort_order)
    if not res:
        raise HTTPException(status_code=404, detail="Wiki 目录不存在。")
    return res


@router.delete("/api/wiki/folders/{folder_id}")
def delete_wiki_folder(folder_id: str):
    if not wiki_service.delete_folder(folder_id):
        raise HTTPException(status_code=404, detail="Wiki 目录不存在。")
    return {"success": True}


@router.get("/api/kbs/{kb_id}/wiki/pages")
def list_wiki_pages(kb_id: str, q: str = "", folder_id: str | None = None):
    _ensure_kb(kb_id)
    return wiki_service.list_pages(kb_id, q=q, folder_id=folder_id)


@router.post("/api/kbs/{kb_id}/wiki/pages")
def create_wiki_page(kb_id: str, payload: WikiPageCreate):
    _ensure_kb(kb_id)
    return wiki_service.create_page(
        kb_id=kb_id,
        title=payload.title,
        content=payload.content,
        slug=payload.slug,
        folder_id=payload.folder_id,
        summary=payload.summary,
        source_doc_ids=payload.source_doc_ids,
        is_pinned=payload.is_pinned,
        status=payload.status,
    )


@router.get("/api/wiki/pages/{page_id}")
def get_wiki_page(page_id: str):
    res = wiki_service.get_page(page_id)
    if not res:
        raise HTTPException(status_code=404, detail="Wiki 页面不存在。")
    return res


@router.patch("/api/wiki/pages/{page_id}")
def update_wiki_page(page_id: str, payload: WikiPageUpdate):
    res = wiki_service.update_page(
        page_id=page_id,
        title=payload.title,
        slug=payload.slug,
        folder_id=payload.folder_id,
        content=payload.content,
        summary=payload.summary,
        source_doc_ids=payload.source_doc_ids,
        is_pinned=payload.is_pinned,
        status=payload.status,
        note=payload.note,
    )
    if not res:
        raise HTTPException(status_code=404, detail="Wiki 页面不存在。")
    return res


@router.delete("/api/wiki/pages/{page_id}")
def delete_wiki_page(page_id: str):
    if not wiki_service.delete_page(page_id):
        raise HTTPException(status_code=404, detail="Wiki 页面不存在。")
    return {"success": True}


@router.get("/api/wiki/pages/{page_id}/revisions")
def list_wiki_revisions(page_id: str):
    if not wiki_service.get_page(page_id):
        raise HTTPException(status_code=404, detail="Wiki 页面不存在。")
    return wiki_service.list_revisions(page_id)


@router.post("/api/wiki/pages/{page_id}/rollback")
def rollback_wiki_page(page_id: str, payload: WikiRollbackRequest):
    res = wiki_service.rollback_page(page_id, payload.revision_id)
    if not res:
        raise HTTPException(status_code=404, detail="页面或修订版本不存在。")
    return res


@router.get("/api/kbs/{kb_id}/wiki/graph")
def get_wiki_graph(kb_id: str):
    _ensure_kb(kb_id)
    return wiki_service.get_wiki_graph(kb_id)


@router.get("/api/kbs/{kb_id}/wiki/issues")
def list_wiki_issues(kb_id: str):
    _ensure_kb(kb_id)
    return wiki_service.list_wiki_issues(kb_id)


@router.post("/api/kbs/{kb_id}/wiki/issues/scan")
def scan_wiki_issues(kb_id: str):
    _ensure_kb(kb_id)
    return wiki_service.scan_wiki_issues(kb_id)


@router.post("/api/wiki/issues/{issue_id}/fix")
def fix_wiki_issue(issue_id: str, payload: WikiFixIssueRequest):
    try:
        return wiki_service.fix_wiki_issue(issue_id, payload.action)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/api/kbs/{kb_id}/wiki/compile")
async def compile_docs_to_wiki(kb_id: str, payload: WikiCompileRequest):
    _ensure_kb(kb_id)
    try:
        return await wiki_service.compile_docs_to_wiki(
            kb_id=kb_id,
            doc_ids=payload.doc_ids,
            folder_id=payload.folder_id,
            custom_prompt=payload.custom_prompt,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
