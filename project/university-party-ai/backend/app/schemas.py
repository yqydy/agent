"""Pydantic request and response schemas."""
from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


ModelType = Literal["chat", "embedding", "rerank", "vlm"]
KbType = Literal["document", "faq"]


class ModelCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    type: ModelType
    provider: str = Field(default="custom", max_length=64)
    source: Literal["remote", "local"] = "remote"
    base_url: str = Field(..., min_length=1, max_length=500)
    model_name: str = Field(..., min_length=1, max_length=200)
    api_key: str = Field(default="", max_length=500)
    dimension: int = Field(default=0, ge=0, le=16384)
    is_default: bool = False


class ModelUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    provider: str | None = Field(default=None, max_length=64)
    source: Literal["remote", "local"] | None = None
    base_url: str | None = Field(default=None, min_length=1, max_length=500)
    model_name: str | None = Field(default=None, min_length=1, max_length=200)
    api_key: str | None = Field(default=None, max_length=500)
    dimension: int | None = Field(default=None, ge=0, le=16384)
    is_default: bool | None = None


class ModelFetchRemoteRequest(BaseModel):
    base_url: str = Field(..., min_length=1, max_length=500)
    api_key: str = Field(default="", max_length=500)
    source: Literal["remote", "local"] = "remote"
    model_id: str | None = None


class ModelTestRequest(BaseModel):
    id: str | None = None
    type: ModelType
    base_url: str = ""
    model_name: str = ""
    api_key: str = ""


class ChunkPreviewRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=50000)
    chunk_size: int = Field(default=512, ge=100, le=4096)
    chunk_overlap: int = Field(default=50, ge=0, le=1024)
    split_markers: list[str] = Field(default_factory=lambda: ["\n\n", "\n", "。"])
    keep_separator: bool = True


class BatchDocActionRequest(BaseModel):
    doc_ids: list[str] = Field(..., min_length=1)
    action: Literal["enable", "disable", "move", "tag", "delete"]
    folder_path: str = "/"
    tag_id: str = ""


class ChunkingConfig(BaseModel):
    enable_parent_child: bool = True
    child_chunk_size: int = Field(default=200, ge=80, le=1024)
    chunk_size: int = Field(default=512, ge=100, le=4096)
    chunk_overlap: int = Field(default=50, ge=0, le=1024)
    split_markers: list[str] = Field(default_factory=lambda: ["\n\n", "\n", "。"])
    keep_separator: bool = True


class IndexingConfig(BaseModel):
    vector_enabled: bool = True
    keyword_enabled: bool = True
    wiki_enabled: bool = True
    graph_enabled: bool = False


class OcrConfig(BaseModel):
    engine: Literal["rapidocr", "vlm", "disabled"] = "rapidocr"
    vlm_model_id: str = ""


class QuestionGenConfig(BaseModel):
    enabled: bool = False
    question_count: int = Field(default=3, ge=1, le=5)


class WikiConfig(BaseModel):
    enabled: bool = True
    auto_compile: bool = False


class ExtractConfig(BaseModel):
    enabled: bool = False
    tags: list[str] = Field(default_factory=lambda: ["包含", "属于", "适用于", "前置步骤", "依据"])
    text: str = ""
    nodes: list[dict[str, Any]] = Field(default_factory=list)
    relations: list[dict[str, Any]] = Field(default_factory=list)


class AutoTagConfig(BaseModel):
    enabled: bool = False


class ProfileConfig(BaseModel):
    enabled: bool = True


class KbCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    kb_type: KbType = "document"
    embedding_model_id: str = ""
    chat_model_id: str = ""
    vlm_model_id: str = ""
    chunking_config: ChunkingConfig = Field(default_factory=ChunkingConfig)
    indexing_config: IndexingConfig = Field(default_factory=IndexingConfig)
    ocr_config: OcrConfig = Field(default_factory=OcrConfig)
    question_gen_config: QuestionGenConfig = Field(default_factory=QuestionGenConfig)
    wiki_config: WikiConfig = Field(default_factory=WikiConfig)
    extract_config: ExtractConfig = Field(default_factory=ExtractConfig)
    auto_tag_config: AutoTagConfig = Field(default_factory=AutoTagConfig)
    profile_config: ProfileConfig = Field(default_factory=ProfileConfig)
    preset_tags: list[str] = Field(default_factory=list)
    preset_wiki_folders: list[str] = Field(default_factory=list)
    is_initialized: bool = True


class KbUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    embedding_model_id: str | None = None
    chat_model_id: str | None = None
    vlm_model_id: str | None = None
    chunking_config: ChunkingConfig | None = None
    indexing_config: IndexingConfig | None = None
    ocr_config: OcrConfig | None = None
    question_gen_config: QuestionGenConfig | None = None
    wiki_config: WikiConfig | None = None
    extract_config: ExtractConfig | None = None
    auto_tag_config: AutoTagConfig | None = None
    profile_config: ProfileConfig | None = None
    is_initialized: bool | None = None


class TagCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    color: str = Field(default="#b42828", max_length=32)


class DocFolderCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    parent_path: str = Field(default="/", max_length=500)


class DocFolderRename(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)


class UrlImportRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=2000)
    title: str = Field(default="", max_length=255)
    tag_id: str = ""
    folder_path: str = "/"


class ManualDocRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    content: str = Field(..., min_length=1, max_length=500000)
    tag_id: str = ""
    folder_path: str = "/"


class DocumentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    tag_id: str | None = None
    tag_ids: list[str] | None = None
    folder_path: str | None = None
    enable_status: Literal["enabled", "disabled"] | None = None


class FaqItemCreate(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    similar_questions: list[str] = Field(default_factory=list)
    answer: str = Field(..., min_length=1, max_length=20000)
    tag_id: str = ""
    enable_status: Literal["enabled", "disabled"] = "enabled"


class FaqItemUpdate(BaseModel):
    question: str | None = Field(default=None, min_length=1, max_length=1000)
    similar_questions: list[str] | None = None
    answer: str | None = Field(default=None, min_length=1, max_length=20000)
    tag_id: str | None = None
    enable_status: Literal["enabled", "disabled"] | None = None


class ChunkCreate(BaseModel):
    content: str = Field(..., min_length=1, max_length=50000)
    section_title: str = Field(default="", max_length=255)
    page_no: int = Field(default=0, ge=0)


class ChunkUpdate(BaseModel):
    content: str | None = Field(default=None, min_length=1, max_length=50000)
    section_title: str | None = Field(default=None, max_length=255)
    enable_status: Literal["enabled", "disabled"] | None = None
    note: str = Field(default="", max_length=255)


class WikiFolderCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    parent_id: str = ""
    sort_order: int = 0


class WikiFolderUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    parent_id: str | None = None
    sort_order: int | None = None


class WikiPageCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    slug: str = Field(default="", max_length=200)
    folder_id: str = ""
    content: str = ""
    summary: str = ""
    source_doc_ids: list[str] = Field(default_factory=list)
    is_pinned: bool = False
    status: Literal["published", "draft"] = "published"


class WikiPageUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    slug: str | None = Field(default=None, max_length=200)
    folder_id: str | None = None
    content: str | None = None
    summary: str | None = None
    source_doc_ids: list[str] | None = None
    is_pinned: bool | None = None
    status: Literal["published", "draft"] | None = None
    note: str = Field(default="", max_length=255)


class WikiCompileRequest(BaseModel):
    doc_ids: list[str] = Field(..., min_length=1)
    folder_id: str = ""
    custom_prompt: str = Field(default="", max_length=1000)


class WikiRollbackRequest(BaseModel):
    revision_id: str


class WikiFixIssueRequest(BaseModel):
    action: Literal["create_target", "remove_link", "dismiss"]


class GraphEntityCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    entity_type: str = Field(default="概念", max_length=64)
    description: str = Field(default="", max_length=2000)
    attributes: dict[str, Any] = Field(default_factory=dict)


class GraphEntityUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    entity_type: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, max_length=2000)
    attributes: dict[str, Any] | None = None


class GraphRelationCreate(BaseModel):
    source_entity_id: str
    target_entity_id: str
    relation_type: str = Field(..., min_length=1, max_length=64)
    description: str = Field(default="", max_length=500)


class GraphExtractRequest(BaseModel):
    doc_ids: list[str] = Field(default_factory=list)


class RetrieveTestRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    kb_ids: list[str] = Field(..., min_length=1)
    mode: Literal["hybrid", "vector", "keyword"] = "hybrid"
    embedding_top_k: int = Field(default=20, ge=1, le=100)
    vector_threshold: float = Field(default=0.2, ge=0.0, le=1.0)
    keyword_threshold: float = Field(default=0.3, ge=0.0, le=1.0)
    enable_rerank: bool = False
    rerank_model_id: str = ""
    rerank_top_k: int = Field(default=10, ge=1, le=50)
    rerank_threshold: float = Field(default=0.3, ge=0.0, le=1.0)
    enable_mmr: bool = True
    enable_query_expansion: bool = True
    include_wiki: bool = True
    include_graph: bool = True
    folder_path: str = ""
    tag_ids: list[str] = Field(default_factory=list)
    doc_ids: list[str] = Field(default_factory=list)


class SessionSettings(BaseModel):
    max_rounds: int = Field(default=5, ge=0, le=20)
    enable_rewrite: bool = True
    enable_rerank: bool = False
    rerank_model_id: str = ""
    enable_web_search: bool = True
    enable_mmr: bool = True
    enable_query_expansion: bool = True
    include_wiki: bool = True
    include_graph: bool = True
    embedding_top_k: int = Field(default=20, ge=1, le=100)
    vector_threshold: float = Field(default=0.2, ge=0.0, le=1.0)
    keyword_threshold: float = Field(default=0.3, ge=0.0, le=1.0)
    rerank_top_k: int = Field(default=10, ge=1, le=50)
    rerank_threshold: float = Field(default=0.3, ge=0.0, le=1.0)
    prompt_template: str = "party_expert"
    fallback_strategy: Literal["fixed", "model"] = "fixed"
    fallback_response: str = "很抱歉，当前知识库及联网搜索均未找到足以支持回答的可靠依据，请补充相关资料或调整问题后重试。"


class SessionCreate(BaseModel):
    title: str = Field(default="新对话", max_length=120)
    kb_ids: list[str] = Field(default_factory=list)
    settings: SessionSettings = Field(default_factory=SessionSettings)


class SessionUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    kb_ids: list[str] | None = None
    settings: dict[str, Any] | None = None
    is_pinned: bool | None = None


class ChatRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=8000)
    kb_ids: list[str] | None = None
    settings: dict[str, Any] | None = None
    attachment_ids: list[str] = Field(default_factory=list)
