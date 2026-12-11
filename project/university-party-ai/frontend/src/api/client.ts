export type ModelType = 'chat' | 'embedding' | 'rerank' | 'vlm';
export type KbType = 'document' | 'faq';

export interface ModelConfig {
  id: string;
  name: string;
  type: ModelType;
  base_url: string;
  model_name: string;
  dimension: number;
  has_key: boolean;
  is_default: boolean;
  created_at: string;
  updated_at: string;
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
  chunking_config: {
    chunk_size: number;
    chunk_overlap: number;
    split_markers: string[];
    keep_separator: boolean;
  };
  indexing_config: {
    vector_enabled: boolean;
    keyword_enabled: boolean;
  };
  ocr_config: {
    engine: 'rapidocr' | 'vlm' | 'disabled';
    vlm_model_id: string;
  };
  question_gen_config: {
    enabled: boolean;
    question_count: number;
  };
  is_pinned: boolean;
  document_count: number;
  chunk_count: number;
  tags: TagItem[];
  created_at: string;
  updated_at: string;
}

export interface DocumentItem {
  id: string;
  kb_id: string;
  source_type: 'file' | 'url' | 'manual' | 'faq';
  title: string;
  filename: string;
  file_ext: string;
  file_size: number;
  source_url: string;
  tag_id: string;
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
  enable_rerank: boolean;
  rerank_model_id: string;
  enable_web_search: boolean;
  enable_mmr: boolean;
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
