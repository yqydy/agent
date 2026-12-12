export type ModelType = 'chat' | 'embedding' | 'rerank' | 'vlm';
export type KbType = 'document' | 'faq';

export interface ModelConfig {
  id: string;
  name: string;
  type: ModelType;
  provider: string;
  source: 'remote' | 'local';
  base_url: string;
  model_name: string;
  dimension: number;
  verified_at: string;
  has_key: boolean;
  is_default: boolean;
  created_at: string;
  updated_at: string;
}

export interface ProviderPreset {
  id: string;
  name: string;
  source: 'remote' | 'local';
  base_url: string;
  requires_key: boolean;
  models: Record<ModelType, string[]>;
}

export interface SystemReadiness {
  has_chat_model: boolean;
  has_embedding_model: boolean;
  has_rerank_model: boolean;
  has_vlm_model: boolean;
  default_chat_model: { id: string; name: string; model_name: string; dimension: number; verified_at: string } | null;
  default_embedding_model: { id: string; name: string; model_name: string; dimension: number; verified_at: string } | null;
  default_rerank_model: { id: string; name: string; model_name: string; verified_at: string } | null;
  default_vlm_model: { id: string; name: string; model_name: string; verified_at: string } | null;
  rapidocr_ready: boolean;
  websearch_online: boolean;
  kb_count: number;
  ready_for_kb: boolean;
  ready_for_chat: boolean;
}

export interface ChunkPreviewItem {
  chunk_index: number;
  section_title: string;
  content: string;
  length: number;
}

export interface TagItem {
  id: string;
  kb_id: string;
  name: string;
  color: string;
  created_at: string;
}

export interface KnowledgeBase {
  id: string;
  name: string;
  description: string;
  kb_type: KbType;
  embedding_model_id: string;
  chat_model_id: string;
  vlm_model_id: string;
  embedding_dimension: number;
  embedding_locked: boolean;
  index_status: '' | 'running' | 'failed' | 'completed';
  index_error: string;
  is_initialized: boolean;
  readiness: {
    ready: boolean;
    missing: string[];
    dimension_mismatch: boolean;
  };
  chunking_config: {
    enable_parent_child?: boolean;
    child_chunk_size?: number;
    chunk_size: number;
    chunk_overlap: number;
    split_markers: string[];
    keep_separator: boolean;
  };
  indexing_config: {
    vector_enabled: boolean;
    keyword_enabled: boolean;
    wiki_enabled: boolean;
    graph_enabled: boolean;
  };
  ocr_config: {
    engine: 'rapidocr' | 'vlm' | 'disabled';
    vlm_model_id: string;
  };
  question_gen_config: {
    enabled: boolean;
    question_count: number;
  };
  wiki_config: {
    enabled: boolean;
    auto_compile: boolean;
  };
  extract_config: {
    enabled: boolean;
    tags: string[];
    text: string;
    nodes: Record<string, unknown>[];
    relations: Record<string, unknown>[];
  };
  auto_tag_config: {
    enabled: boolean;
  };
  profile_config: {
    enabled: boolean;
  };
  generated_profile: string;
  is_pinned: boolean;
  document_count: number;
  chunk_count: number;
  wiki_page_count: number;
  graph_entity_count: number;
  image_count: number;
  tags: TagItem[];
  created_at: string;
  updated_at: string;
}

export interface DocFolder {
  id: string;
  kb_id: string;
  path: string;
  name: string;
  parent_path: string;
  created_at: string;
}

export interface DocumentItem {
  has_snapshot?: boolean;
  id: string;
  kb_id: string;
  source_type: 'file' | 'url' | 'manual' | 'faq';
  title: string;
  filename: string;
  file_ext: string;
  file_size: number;
  source_url: string;
  folder_path: string;
  tag_id: string;
  tag_ids: string[];
  profile: {
    topic?: string;
    doc_type?: string;
    scope?: string;
    sample_questions?: string[];
  };
  parse_status: string;
  progress_stage: string;
  error_message: string;
  enable_status: 'enabled' | 'disabled';
  summary: string;
  chunk_count: number;
  ocr_pages: number;
  created_at: string;
  updated_at: string;
}

export interface ChunkImageItem {
  id: string;
  kb_id: string;
  doc_id: string;
  doc_title: string;
  filename: string;
  page_no: number;
  mime_type: string;
  width: number;
  height: number;
  ocr_text: string;
  caption: string;
  url: string;
  created_at: string;
}

export interface WikiFolder {
  id: string;
  kb_id: string;
  parent_id: string;
  name: string;
  sort_order: number;
  created_at: string;
  updated_at: string;
}

export interface WikiPageSummary {
  id: string;
  kb_id: string;
  folder_id: string;
  slug: string;
  title: string;
  summary: string;
  source_doc_ids: string[];
  out_links: string[];
  is_pinned: boolean;
  status: 'published' | 'draft';
  created_at: string;
  updated_at: string;
}

export interface WikiPageDetail extends WikiPageSummary {
  content: string;
  backlinks: { id: string; slug: string; title: string }[];
  outlink_targets: { label: string; target: { id: string; slug: string; title: string } | null; broken: boolean }[];
}

export interface WikiRevision {
  id: string;
  page_id: string;
  version: number;
  title: string;
  content: string;
  source: string;
  note: string;
  diff: string;
  created_at: string;
}

export interface WikiIssue {
  id: string;
  kb_id: string;
  page_id: string;
  page_title: string;
  issue_type: 'broken_link' | 'orphan_page' | 'empty_content' | 'source_outdated';
  target_slug: string;
  detail: string;
  status: 'open' | 'resolved';
  created_at: string;
}

export interface GraphNode {
  id: string;
  title: string;
  name?: string;
  group?: string;
  entity_type?: string;
  description?: string;
  degree: number;
  slug?: string;
}

export interface GraphEdge {
  id?: string;
  source: string;
  target: string;
  label?: string;
  broken?: boolean;
}

export interface GraphEntityDetail {
  id: string;
  kb_id: string;
  name: string;
  entity_type: string;
  description: string;
  attributes: Record<string, unknown>;
  source_chunks: { id: string; doc_id: string; doc_title: string; page_no: number; content: string }[];
  relations: { id: string; source_entity_id: string; target_entity_id: string; source_name: string; target_name: string; relation_type: string; description: string }[];
}

export interface ChunkRevision {
  id: string;
  previous_content: string;
  new_content: string;
  note: string;
  created_at: string;
}

export interface ChunkItem {
  id: string;
  kb_id: string;
  doc_id: string;
  chunk_index: number;
  content: string;
  page_no: number;
  section_title: string;
  source_type: string;
  enable_status: 'enabled' | 'disabled';
  generated_questions: string[];
  revisions: ChunkRevision[];
  created_at: string;
  updated_at: string;
}

export interface FaqItem {
  id: string;
  kb_id: string;
  doc_id: string;
  question: string;
  similar_questions: string[];
  answer: string;
  tag_id: string;
  enable_status: 'enabled' | 'disabled';
  created_at: string;
  updated_at: string;
}

export interface RetrieveHit {
  chunk_id: string;
  kb_id: string;
  kb_name: string;
  doc_id: string;
  doc_title: string;
  filename: string;
  chunk_index: number;
  chunk_type: string;
  content: string;
  answer_content: string;
  matched_question: string;
  scope_label: string;
  matched_passage: string;
  evidence_score: number;
  page_no: number;
  section_title: string;
  source_type: string;
  vector_score: number;
  keyword_score: number;
  rrf_score: number;
  rerank_score: number;
  final_score: number;
  match_sources: string[];
}

export interface SessionSettings {
  max_rounds: number;
  enable_rewrite: boolean;
  enable_query_expansion: boolean;
  enable_rerank: boolean;
  rerank_model_id: string;
  enable_web_search: boolean;
  enable_mmr: boolean;
  include_wiki: boolean;
  include_graph: boolean;
  embedding_top_k: number;
  vector_threshold: number;
  keyword_threshold: number;
  rerank_top_k: number;
  rerank_threshold: number;
  prompt_template: string;
  fallback_strategy: 'fixed' | 'model';
  fallback_response: string;
}

export interface ChatReference {
  source: 'kb' | 'web';
  chunk_id?: string;
  kb_id?: string;
  kb_name?: string;
  doc_id?: string;
  knowledge_title: string;
  filename?: string;
  page_no?: number;
  section_title?: string;
  chunk_type?: string;
  matched_question?: string;
  scope_label?: string;
  matched_passage?: string;
  content: string;
  url?: string;
  vector_score?: number;
  keyword_score?: number;
  rerank_score?: number;
  final_score?: number;
  match_sources?: string[];
}

export interface ChatMessage {
  id: string;
  session_id?: string;
  role: 'user' | 'assistant';
  content: string;
  reasoning_content?: string;
  references?: ChatReference[];
  attachments?: { id: string; name: string }[];
  rewritten_query?: string;
  intent?: string;
  is_fallback?: boolean;
  status?: string;
  created_at?: string;
}

export interface ChatSession {
  id: string;
  title: string;
  kb_ids: string[];
  settings: SessionSettings;
  is_pinned: boolean;
  created_at: string;
  updated_at: string;
  messages?: ChatMessage[];
}

export async function api<T = unknown>(path: string, options: RequestInit = {}): Promise<T> {
  const isFormData = typeof FormData !== 'undefined' && options.body instanceof FormData;
  const headers: Record<string, string> = isFormData
    ? {}
    : { 'Content-Type': 'application/json' };
  const resp = await fetch(path, {
    ...options,
    headers: { ...headers, ...(options.headers as Record<string, string> | undefined) },
  });
  const text = await resp.text();
  let data: Record<string, unknown> = {};
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { detail: text };
    }
  }
  if (!resp.ok) {
    throw new Error(String(data.detail || data.error || `请求失败 (${resp.status})`));
  }
  return data as T;
}

export interface StreamHandlers {
  onStatus?: (data: { stage: string; message: string }) => void;
  onRewrite?: (data: { rewritten_query: string; intent: string }) => void;
  onReferences?: (data: { references: ChatReference[]; used_web_fallback: boolean }) => void;
  onThinking?: (data: { content: string }) => void;
  onDelta?: (data: { content: string }) => void;
  onDone?: (data: { answer: string; thinking: string; is_fallback: boolean; message_id: string; session_title: string }) => void;
  onError?: (data: { message: string }) => void;
}

export async function streamChat(
  sessionId: string,
  body: Record<string, unknown>,
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const resp = await fetch(`/api/sessions/${sessionId}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  });
  if (!resp.ok || !resp.body) {
    const errText = await resp.text().catch(() => '');
    let msg = `请求失败 (${resp.status})`;
    try {
      const parsed = JSON.parse(errText);
      msg = parsed.detail || parsed.error || msg;
    } catch {
      if (errText) msg = errText;
    }
    throw new Error(msg);
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';

  const dispatch = (rawEvent: string) => {
    const lines = rawEvent.split(/\r?\n/);
    let eventName = 'message';
    const dataLines: string[] = [];
    for (const line of lines) {
      if (line.startsWith('event:')) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trim());
      }
    }
    if (!dataLines.length) return;
    let payload: unknown;
    try {
      payload = JSON.parse(dataLines.join('\n'));
    } catch {
      return;
    }
    if (eventName === 'status') handlers.onStatus?.(payload as { stage: string; message: string });
    else if (eventName === 'rewrite') handlers.onRewrite?.(payload as { rewritten_query: string; intent: string });
    else if (eventName === 'references') handlers.onReferences?.(payload as { references: ChatReference[]; used_web_fallback: boolean });
    else if (eventName === 'thinking') handlers.onThinking?.(payload as { content: string });
    else if (eventName === 'delta') handlers.onDelta?.(payload as { content: string });
    else if (eventName === 'done') handlers.onDone?.(payload as { answer: string; thinking: string; is_fallback: boolean; message_id: string; session_title: string });
    else if (eventName === 'error') handlers.onError?.(payload as { message: string });
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split(/\r?\n\r?\n/);
    buffer = parts.pop() || '';
    for (const part of parts) {
      if (part.trim()) dispatch(part);
    }
  }
  if (buffer.trim()) {
    dispatch(buffer);
  }
}
