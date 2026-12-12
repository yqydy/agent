"""Runtime configuration, directories, and default RAG parameters."""
from __future__ import annotations

import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
BACKEND_DIR = APP_DIR.parent
PROJECT_DIR = BACKEND_DIR.parent
FRONTEND_DIST = PROJECT_DIR / "frontend" / "dist"

DEFAULT_DATA_ROOT = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "UniversityPartyAI"
DATA_DIR = Path(os.environ.get("PARTY_AI_DATA_DIR", str(DEFAULT_DATA_ROOT))).resolve()
DB_PATH = Path(os.environ.get("PARTY_AI_DB_PATH", str(DATA_DIR / "party-ai.sqlite"))).resolve()
UPLOAD_DIR = DATA_DIR / "uploads"
IMAGE_DIR = DATA_DIR / "images"

HOST = "127.0.0.1"
PORT = int(os.environ.get("PARTY_AI_PORT", "8090"))
WEBSEARCH_URL = os.environ.get("PARTY_WEBSEARCH_URL", "http://127.0.0.1:8317").rstrip("/")

DEFAULT_CHUNKING: dict = {
    "chunk_size": 512,
    "enable_parent_child": True,
    "child_chunk_size": 200,
    "chunk_overlap": 50,
    "split_markers": ["\n\n", "\n", "。"],
    "keep_separator": True,
}

DEFAULT_INDEXING: dict = {
    "vector_enabled": True,
    "keyword_enabled": True,
    "wiki_enabled": True,
    "graph_enabled": False,
}

DEFAULT_OCR: dict = {
    "engine": "rapidocr",  # "rapidocr" | "vlm" | "disabled"
    "vlm_model_id": "",
}

DEFAULT_QUESTION_GEN: dict = {
    "enabled": False,
    "question_count": 3,
}

DEFAULT_WIKI_CONFIG: dict = {
    "enabled": True,
    "auto_compile": False,
}

DEFAULT_EXTRACT_CONFIG: dict = {
    "enabled": False,
    "tags": ["包含", "属于", "适用于", "前置步骤", "依据"],
    "text": "",
    "nodes": [],
    "relations": [],
}

DEFAULT_AUTO_TAG_CONFIG: dict = {
    "enabled": False,
}

DEFAULT_PROFILE_CONFIG: dict = {
    "enabled": True,
}

DEFAULT_SESSION_SETTINGS: dict = {
    "max_rounds": 5,
    "enable_rewrite": True,
    "enable_rerank": False,
    "rerank_model_id": "",
    "enable_web_search": True,
    "enable_mmr": True,
    "enable_query_expansion": True,
    "include_wiki": True,
    "include_graph": True,
    "embedding_top_k": 20,
    "vector_threshold": 0.2,
    "keyword_threshold": 0.3,
    "rerank_top_k": 10,
    "rerank_threshold": 0.3,
    "prompt_template": "party_expert",
    "fallback_strategy": "fixed",
    "fallback_response": "很抱歉，当前知识库及联网搜索均未找到足以支持回答的可靠依据，请补充相关资料或调整问题后重试。",
}

SUPPORTED_UPLOAD_EXTENSIONS = {
    ".txt",
    ".md",
    ".markdown",
    ".pdf",
    ".docx",
    ".doc",
    ".xlsx",
    ".xls",
    ".csv",
    ".pptx",
    ".html",
    ".htm",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".bmp",
}

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def ensure_dirs() -> None:
    """Create local data, upload, and extracted image directories if absent."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
