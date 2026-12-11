"""SQLite database initialization, FTS5 Chinese tokenization, and connection helpers."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

import jieba

from . import config

_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
_TOKEN_RE = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]+")


def utc_now() -> str:
    """Return ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).isoformat()


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a WAL-mode SQLite connection with row factory and foreign keys enabled."""
    target = db_path or config.DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=10000")
    return conn


@contextmanager
def db_session(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Context manager yielding a committed/rolled-back SQLite connection."""
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, col_def: str) -> None:
    """Idempotently add a column to an existing SQLite table if missing."""
    cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_def}")


def init_db(db_path: Path | None = None) -> None:
    """Initialize all relational tables, indexes, and FTS5 virtual tables."""
    config.ensure_dirs()
    with db_session(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS models (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                type TEXT NOT NULL,
                provider TEXT NOT NULL DEFAULT 'custom',
                source TEXT NOT NULL DEFAULT 'remote',
                base_url TEXT NOT NULL DEFAULT '',
                model_name TEXT NOT NULL DEFAULT '',
                api_key TEXT NOT NULL DEFAULT '',
                dimension INTEGER NOT NULL DEFAULT 0,
                verified_at TEXT NOT NULL DEFAULT '',
                is_default INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS knowledge_bases (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                kb_type TEXT NOT NULL DEFAULT 'document',
                embedding_model_id TEXT NOT NULL DEFAULT '',
                chat_model_id TEXT NOT NULL DEFAULT '',
                vlm_model_id TEXT NOT NULL DEFAULT '',
                embedding_dimension INTEGER NOT NULL DEFAULT 0,
                is_initialized INTEGER NOT NULL DEFAULT 1,
                chunking_config_json TEXT NOT NULL,
                indexing_config_json TEXT NOT NULL,
                ocr_config_json TEXT NOT NULL,
                question_gen_config_json TEXT NOT NULL,
                wiki_config_json TEXT NOT NULL DEFAULT '{"enabled":true,"auto_compile":false}',
                extract_config_json TEXT NOT NULL DEFAULT '{"enabled":false,"tags":["包含","属于","适用于","前置步骤","依据"],"text":"","nodes":[],"relations":[]}',
                auto_tag_config_json TEXT NOT NULL DEFAULT '{"enabled":false}',
                profile_config_json TEXT NOT NULL DEFAULT '{"enabled":true}',
                generated_profile TEXT NOT NULL DEFAULT '',
                is_pinned INTEGER NOT NULL DEFAULT 0,
                pinned_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS knowledge_tags (
                id TEXT PRIMARY KEY,
                kb_id TEXT NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                color TEXT NOT NULL DEFAULT '#b42828',
                created_at TEXT NOT NULL,
                UNIQUE(kb_id, name)
            );

            CREATE TABLE IF NOT EXISTS doc_folders (
                id TEXT PRIMARY KEY,
                kb_id TEXT NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
                path TEXT NOT NULL,
                name TEXT NOT NULL,
                parent_path TEXT NOT NULL DEFAULT '/',
                created_at TEXT NOT NULL,
                UNIQUE(kb_id, path)
            );

            CREATE TABLE IF NOT EXISTS documents (
                id TEXT PRIMARY KEY,
                kb_id TEXT NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
                source_type TEXT NOT NULL DEFAULT 'file',
                title TEXT NOT NULL,
                filename TEXT NOT NULL DEFAULT '',
                file_ext TEXT NOT NULL DEFAULT '',
                file_size INTEGER NOT NULL DEFAULT 0,
                file_hash TEXT NOT NULL DEFAULT '',
                stored_path TEXT NOT NULL DEFAULT '',
                source_url TEXT NOT NULL DEFAULT '',
                folder_path TEXT NOT NULL DEFAULT '/',
                tag_id TEXT DEFAULT '',
                tag_ids_json TEXT NOT NULL DEFAULT '[]',
                profile_json TEXT NOT NULL DEFAULT '{}',
                parse_status TEXT NOT NULL DEFAULT 'unprocessed',
                progress_stage TEXT NOT NULL DEFAULT '',
                error_message TEXT NOT NULL DEFAULT '',
                enable_status TEXT NOT NULL DEFAULT 'enabled',
                summary TEXT NOT NULL DEFAULT '',
                chunk_count INTEGER NOT NULL DEFAULT 0,
                ocr_pages INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_documents_kb ON documents(kb_id);
            CREATE INDEX IF NOT EXISTS idx_documents_hash ON documents(kb_id, file_hash);

            CREATE TABLE IF NOT EXISTS chunks (
                id TEXT PRIMARY KEY,
                kb_id TEXT NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
                doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                chunk_index INTEGER NOT NULL DEFAULT 0,
                chunk_type TEXT NOT NULL DEFAULT 'text',
                parent_chunk_id TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL,
                tokenized_content TEXT NOT NULL DEFAULT '',
                answer_content TEXT NOT NULL DEFAULT '',
                similar_questions_json TEXT NOT NULL DEFAULT '[]',
                page_no INTEGER NOT NULL DEFAULT 0,
                section_title TEXT NOT NULL DEFAULT '',
                source_type TEXT NOT NULL DEFAULT 'text',
                enable_status TEXT NOT NULL DEFAULT 'enabled',
                embedding BLOB,
                embedding_dim INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_chunks_kb ON chunks(kb_id);
            CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id, chunk_index);
            CREATE INDEX IF NOT EXISTS idx_chunks_parent ON chunks(parent_chunk_id);

            CREATE TABLE IF NOT EXISTS chunk_revisions (
                id TEXT PRIMARY KEY,
                chunk_id TEXT NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
                previous_content TEXT NOT NULL,
                new_content TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_chunk_revisions_chunk ON chunk_revisions(chunk_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS chunk_images (
                id TEXT PRIMARY KEY,
                kb_id TEXT NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
                doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                chunk_id TEXT NOT NULL DEFAULT '',
                page_no INTEGER NOT NULL DEFAULT 0,
                file_path TEXT NOT NULL,
                mime_type TEXT NOT NULL DEFAULT 'image/png',
                width INTEGER NOT NULL DEFAULT 0,
                height INTEGER NOT NULL DEFAULT 0,
                ocr_text TEXT NOT NULL DEFAULT '',
                caption TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_chunk_images_kb ON chunk_images(kb_id, doc_id);

            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                chunk_id UNINDEXED,
                kb_id UNINDEXED,
                doc_id UNINDEXED,
                tokenized_content
            );

            CREATE TABLE IF NOT EXISTS wiki_folders (
                id TEXT PRIMARY KEY,
                kb_id TEXT NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
                parent_id TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL,
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS wiki_pages (
                id TEXT PRIMARY KEY,
                kb_id TEXT NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
                folder_id TEXT NOT NULL DEFAULT '',
                slug TEXT NOT NULL,
                title TEXT NOT NULL,
                content TEXT NOT NULL DEFAULT '',
                summary TEXT NOT NULL DEFAULT '',
                source_doc_ids_json TEXT NOT NULL DEFAULT '[]',
                out_links_json TEXT NOT NULL DEFAULT '[]',
                is_pinned INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'published',
                tokenized_content TEXT NOT NULL DEFAULT '',
                embedding BLOB,
                embedding_dim INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(kb_id, slug)
            );

            CREATE INDEX IF NOT EXISTS idx_wiki_pages_kb ON wiki_pages(kb_id);

            CREATE TABLE IF NOT EXISTS wiki_page_revisions (
                id TEXT PRIMARY KEY,
                page_id TEXT NOT NULL REFERENCES wiki_pages(id) ON DELETE CASCADE,
                version INTEGER NOT NULL,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'manual',
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_wiki_revisions_page ON wiki_page_revisions(page_id, version DESC);

            CREATE TABLE IF NOT EXISTS wiki_page_issues (
                id TEXT PRIMARY KEY,
                kb_id TEXT NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
                page_id TEXT NOT NULL REFERENCES wiki_pages(id) ON DELETE CASCADE,
                issue_type TEXT NOT NULL,
                target_slug TEXT NOT NULL DEFAULT '',
                detail TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS wiki_pages_fts USING fts5(
                page_id UNINDEXED,
                kb_id UNINDEXED,
                tokenized_content
            );

            CREATE TABLE IF NOT EXISTS graph_entities (
                id TEXT PRIMARY KEY,
                kb_id TEXT NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                entity_type TEXT NOT NULL DEFAULT '概念',
                description TEXT NOT NULL DEFAULT '',
                attributes_json TEXT NOT NULL DEFAULT '{}',
                source_doc_ids_json TEXT NOT NULL DEFAULT '[]',
                source_chunk_ids_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(kb_id, name)
            );

            CREATE INDEX IF NOT EXISTS idx_graph_entities_kb ON graph_entities(kb_id);

            CREATE TABLE IF NOT EXISTS graph_relations (
                id TEXT PRIMARY KEY,
                kb_id TEXT NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
                source_entity_id TEXT NOT NULL REFERENCES graph_entities(id) ON DELETE CASCADE,
                target_entity_id TEXT NOT NULL REFERENCES graph_entities(id) ON DELETE CASCADE,
                relation_type TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                weight REAL NOT NULL DEFAULT 1.0,
                source_chunk_ids_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_graph_relations_kb ON graph_relations(kb_id);

            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL DEFAULT '新对话',
                kb_ids_json TEXT NOT NULL DEFAULT '[]',
                settings_json TEXT NOT NULL DEFAULT '{}',
                is_pinned INTEGER NOT NULL DEFAULT 0,
                pinned_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                role TEXT NOT NULL,
                content TEXT NOT NULL DEFAULT '',
                reasoning_content TEXT NOT NULL DEFAULT '',
                references_json TEXT NOT NULL DEFAULT '[]',
                attachments_json TEXT NOT NULL DEFAULT '[]',
                rewritten_query TEXT NOT NULL DEFAULT '',
                intent TEXT NOT NULL DEFAULT '',
                is_fallback INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'completed',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, created_at);
            """
        )

        # Idempotent column upgrades for existing databases
        _ensure_column(conn, "models", "provider", "TEXT NOT NULL DEFAULT 'custom'")
        _ensure_column(conn, "models", "source", "TEXT NOT NULL DEFAULT 'remote'")
        _ensure_column(conn, "models", "verified_at", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "knowledge_bases", "embedding_dimension", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "knowledge_bases", "is_initialized", "INTEGER NOT NULL DEFAULT 1")
        _ensure_column(conn, "knowledge_bases", "wiki_config_json", "TEXT NOT NULL DEFAULT '{\"enabled\":true,\"auto_compile\":false}'")
        _ensure_column(conn, "knowledge_bases", "extract_config_json", "TEXT NOT NULL DEFAULT '{\"enabled\":false,\"tags\":[\"包含\",\"属于\",\"适用于\",\"前置步骤\",\"依据\"],\"text\":\"\",\"nodes\":[],\"relations\":[]}'")
        _ensure_column(conn, "knowledge_bases", "auto_tag_config_json", "TEXT NOT NULL DEFAULT '{\"enabled\":false}'")
        _ensure_column(conn, "knowledge_bases", "profile_config_json", "TEXT NOT NULL DEFAULT '{\"enabled\":true}'")
        _ensure_column(conn, "knowledge_bases", "generated_profile", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "documents", "folder_path", "TEXT NOT NULL DEFAULT '/'")
        _ensure_column(conn, "documents", "profile_json", "TEXT NOT NULL DEFAULT '{}'")
        _ensure_column(conn, "documents", "tag_ids_json", "TEXT NOT NULL DEFAULT '[]'")


def tokenize_for_fts(text: str) -> str:
    """Segment Chinese and alphanumeric text into space-separated FTS5 tokens."""
    if not text:
        return ""
    lowered = text.lower()
    tokens: list[str] = []
    for seg in _TOKEN_RE.findall(lowered):
        if _CJK_RUN_RE.fullmatch(seg):
            # Combine jieba search-mode words and CJK bigrams for high recall
            for word in jieba.cut_for_search(seg):
                w = word.strip()
                if w:
                    tokens.append(w)
            if len(seg) >= 2:
                for i in range(len(seg) - 1):
                    tokens.append(seg[i : i + 2])
            elif len(seg) == 1:
                tokens.append(seg)
        else:
            tokens.append(seg)
    return " ".join(tokens)


def sanitize_fts5_query(query: str, max_tokens: int = 24) -> str:
    """Convert raw user text into a safe FTS5 OR query without syntax characters."""
    if not query or not query.strip():
        return ""
    lowered = query.lower()
    raw_terms: list[str] = []
    seen: set[str] = set()
    for seg in _TOKEN_RE.findall(lowered):
        if _CJK_RUN_RE.fullmatch(seg):
            words = [w.strip() for w in jieba.cut(seg) if w.strip()]
            # Fall back to bigrams when single run is long or jieba returns whole phrase
            candidates = list(words)
            if len(seg) >= 2:
                for i in range(len(seg) - 1):
                    candidates.append(seg[i : i + 2])
            for item in candidates:
                if item not in seen:
                    seen.add(item)
                    raw_terms.append(item)
        else:
            if seg not in seen:
                seen.add(seg)
                raw_terms.append(seg)
        if len(raw_terms) >= max_tokens:
            break
    if not raw_terms:
        return ""
    return " OR ".join(f'"{term}"' for term in raw_terms[:max_tokens])


def sync_chunk_fts(
    conn: sqlite3.Connection,
    chunk_id: str,
    kb_id: str,
    doc_id: str,
    tokenized_content: str,
) -> None:
    """Replace the FTS5 entry for a single chunk."""
    conn.execute("DELETE FROM chunks_fts WHERE chunk_id = ?", (chunk_id,))
    if tokenized_content.strip():
        conn.execute(
            "INSERT INTO chunks_fts (chunk_id, kb_id, doc_id, tokenized_content) VALUES (?, ?, ?, ?)",
            (chunk_id, kb_id, doc_id, tokenized_content),
        )


def delete_chunk_fts(conn: sqlite3.Connection, chunk_id: str) -> None:
    """Remove a chunk from FTS5."""
    conn.execute("DELETE FROM chunks_fts WHERE chunk_id = ?", (chunk_id,))


def delete_doc_fts(conn: sqlite3.Connection, doc_id: str) -> None:
    """Remove all chunks belonging to a document from FTS5."""
    conn.execute("DELETE FROM chunks_fts WHERE doc_id = ?", (doc_id,))


def delete_kb_fts(conn: sqlite3.Connection, kb_id: str) -> None:
    """Remove all chunks belonging to a knowledge base from FTS5."""
    conn.execute("DELETE FROM chunks_fts WHERE kb_id = ?", (kb_id,))


def sync_wiki_fts(
    conn: sqlite3.Connection,
    page_id: str,
    kb_id: str,
    tokenized_content: str,
) -> None:
    """Replace the FTS5 entry for a single Wiki page."""
    conn.execute("DELETE FROM wiki_pages_fts WHERE page_id = ?", (page_id,))
    if tokenized_content.strip():
        conn.execute(
            "INSERT INTO wiki_pages_fts (page_id, kb_id, tokenized_content) VALUES (?, ?, ?)",
            (page_id, kb_id, tokenized_content),
        )


def delete_wiki_fts(conn: sqlite3.Connection, page_id: str) -> None:
    """Remove a Wiki page from FTS5."""
    conn.execute("DELETE FROM wiki_pages_fts WHERE page_id = ?", (page_id,))


def delete_kb_wiki_fts(conn: sqlite3.Connection, kb_id: str) -> None:
    """Remove all Wiki pages belonging to a knowledge base from FTS5."""
    conn.execute("DELETE FROM wiki_pages_fts WHERE kb_id = ?", (kb_id,))


def json_loads_safe(raw: str | None, default):
    """Safely parse JSON text with a fallback default."""
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default
