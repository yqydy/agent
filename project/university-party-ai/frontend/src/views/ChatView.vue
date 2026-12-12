<script setup lang="ts">
import { ref, computed, watch, nextTick } from 'vue';
import {
  Send,
  Square,
  SlidersHorizontal,
  Paperclip,
  Globe,
  Database,
  ChevronDown,
  ChevronRight,
  Sparkles,
  ExternalLink,
  X,
} from 'lucide-vue-next';
import {
  api,
  streamChat,
  type ChatMessage,
  type ChatReference,
  type ChatSession,
  type KnowledgeBase,
  type ModelConfig,
  type SessionSettings,
} from '../api/client';
import { renderMarkdown } from '../utils/markdown';

const props = defineProps<{
  kbs: KnowledgeBase[];
  models: ModelConfig[];
  session: ChatSession | null;
}>();

const emit = defineEmits<{
  (e: 'session-created', s: ChatSession): void;
  (e: 'sessions-changed'): void;
}>();

const messages = ref<ChatMessage[]>([]);
const selectedKbIds = ref<string[]>([]);
const enableWebSearch = ref(true);
const showSettings = ref(false);
const settings = ref<SessionSettings>({
  max_rounds: 5,
  enable_rewrite: true,
  enable_query_expansion: true,
  enable_rerank: false,
  rerank_model_id: '',
  enable_web_search: true,
  enable_mmr: true,
  include_wiki: true,
  include_graph: true,
  embedding_top_k: 20,
  vector_threshold: 0.2,
  keyword_threshold: 0.3,
  rerank_top_k: 10,
  rerank_threshold: 0.3,
  prompt_template: 'party_expert',
  fallback_strategy: 'fixed',
  fallback_response: '很抱歉，当前知识库及联网搜索均未找到足以支持回答的可靠依据，请补充相关资料或调整问题后重试。',
});

const question = ref('');
const streaming = ref(false);
const stageHint = ref('');
const statusMsg = ref('');
const attachments = ref<{ id: string; name: string }[]>([]);
const attachInput = ref<HTMLInputElement | null>(null);
const scrollContainer = ref<HTMLElement | null>(null);
const expandedThink = ref<Record<string, boolean>>({});
const activeRefDetail = ref<{ index: number; ref: ChatReference } | null>(null);
const showKbDropdown = ref(false);

let abortController: AbortController | null = null;

const rerankModels = computed(() => props.models.filter((m) => m.type === 'rerank'));
const selectedKbLabel = computed(() => {
  if (!selectedKbIds.value.length) return '未使用知识库（纯对话 / 联网）';
  const names = selectedKbIds.value
    .map((id) => props.kbs.find((k) => k.id === id)?.name)
    .filter(Boolean);
  return names.length ? names.join('、') : `已选 ${selectedKbIds.value.length} 个知识库`;
});

watch(
  () => props.session,
  (s) => {
    if (s) {
      messages.value = s.messages ? [...s.messages] : [];
      selectedKbIds.value = [...s.kb_ids];
      settings.value = { ...s.settings };
      enableWebSearch.value = s.settings.enable_web_search;
      scrollToBottom();
    } else {
      messages.value = [];
      if (!selectedKbIds.value.length && props.kbs.length) {
        selectedKbIds.value = [props.kbs[0].id];
      }
    }
  },
  { immediate: true },
);

watch(
  () => props.kbs,
  (list) => {
    if (!props.session && !selectedKbIds.value.length && list.length) {
      selectedKbIds.value = [list[0].id];
    }
  },
);

function scrollToBottom() {
  nextTick(() => {
    if (scrollContainer.value) {
      scrollContainer.value.scrollTop = scrollContainer.value.scrollHeight;
    }
  });
}

function toggleKbSelection(id: string) {
  if (selectedKbIds.value.includes(id)) {
    selectedKbIds.value = selectedKbIds.value.filter((x) => x !== id);
  } else {
    selectedKbIds.value = [...selectedKbIds.value, id];
  }
}

async function handleAttachment(e: Event) {
  const input = e.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  statusMsg.value = `正在解析附件 ${file.name}…`;
  try {
    const fd = new FormData();
    fd.append('file', file);
    const res = await api<{ id: string; name: string }>('/api/chat/attachments', { method: 'POST', body: fd });
    attachments.value.push({ id: res.id, name: res.name });
    statusMsg.value = '';
  } catch (err) {
    statusMsg.value = `附件解析失败：${(err as Error).message}`;
  } finally {
    input.value = '';
  }
}

function onMarkdownClick(e: MouseEvent, msg: ChatMessage) {
  const target = e.target as HTMLElement | null;
  if (!target) return;
  const pill = target.closest('.cite-pill') as HTMLElement | null;
  if (!pill || !msg.references?.length) return;
  const idx = Number(pill.dataset.refIndex || '0');
  const item = msg.references[idx - 1];
  if (item) activeRefDetail.value = { index: idx, ref: item };
}

function stopStreaming() {
  abortController?.abort();
  abortController = null;
  streaming.value = false;
  stageHint.value = '';
}

async function sendQuestion() {
  const q = question.value.trim();
  if (!q || streaming.value) return;

  statusMsg.value = '';
  question.value = '';
  streaming.value = true;
  stageHint.value = '正在准备对话…';

  let currentSession = props.session;
  try {
    if (!currentSession) {
      currentSession = await api<ChatSession>('/api/sessions', {
        method: 'POST',
        body: JSON.stringify({
          title: '新对话',
          kb_ids: selectedKbIds.value,
          settings: { ...settings.value, enable_web_search: enableWebSearch.value },
        }),
      });
      emit('session-created', currentSession);
    }

    const attCopy = [...attachments.value];
    attachments.value = [];

    messages.value.push({
      id: `u-${Date.now()}`,
      role: 'user',
      content: q,
      attachments: attCopy,
    });

    const asstMsg: ChatMessage = {
      id: `a-${Date.now()}`,
      role: 'assistant',
      content: '',
      reasoning_content: '',
      references: [],
    };
    messages.value.push(asstMsg);
    scrollToBottom();

    abortController = new AbortController();
    await streamChat(
      currentSession.id,
      {
        query: q,
        kb_ids: selectedKbIds.value,
        settings: { ...settings.value, enable_web_search: enableWebSearch.value },
        attachment_ids: attCopy.map((a) => a.id),
      },
      {
        onStatus(d) {
          stageHint.value = d.message;
        },
        onRewrite(d) {
          asstMsg.rewritten_query = d.rewritten_query;
          asstMsg.intent = d.intent;
        },
        onReferences(d) {
          asstMsg.references = d.references;
          asstMsg.is_fallback = d.used_web_fallback;
        },
        onThinking(d) {
          asstMsg.reasoning_content = (asstMsg.reasoning_content || '') + d.content;
          expandedThink.value[asstMsg.id] = true;
          scrollToBottom();
        },
        onDelta(d) {
          stageHint.value = '';
          asstMsg.content += d.content;
          scrollToBottom();
        },
        onDone(d) {
          asstMsg.id = d.message_id || asstMsg.id;
          asstMsg.content = d.answer;
          asstMsg.reasoning_content = d.thinking;
          asstMsg.is_fallback = d.is_fallback;
          stageHint.value = '';
          emit('sessions-changed');
        },
        onError(d) {
          asstMsg.status = 'failed';
          asstMsg.content = d.message;
          stageHint.value = '';
        },
      },
      abortController.signal,
    );
  } catch (err) {
    if ((err as Error).name !== 'AbortError') {
      const msg = (err as Error).message || '请求失败';
      const last = messages.value[messages.value.length - 1];
      if (last && last.role === 'assistant') {
        last.status = 'failed';
        last.content = msg;
      }
      statusMsg.value = msg;
    }
  } finally {
    streaming.value = false;
    stageHint.value = '';
    abortController = null;
    scrollToBottom();
  }
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
    e.preventDefault();
    sendQuestion();
  }
}
</script>

<template>
  <div style="display: flex; flex-direction: column; height: 100%; overflow: hidden;">
    <!-- Top Bar -->
    <div style="padding: 12px 24px; border-bottom: 1px solid var(--border); display: flex; align-items: center; gap: 10px; flex-wrap: wrap; background: #fff;">
      <!-- Multi-KB Picker -->
      <div style="position: relative;">
        <button id="kbPickerBtn" class="btn btn-sm" @click="showKbDropdown = !showKbDropdown">
          <Database :size="14" style="color: var(--accent);" />
          <span style="max-width: 260px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">{{ selectedKbLabel }}</span>
          <ChevronDown :size="14" />
        </button>
        <div
          v-if="showKbDropdown"
          style="position: absolute; top: 38px; left: 0; width: 300px; background: #fff; border: 1px solid var(--border); border-radius: 10px; box-shadow: 0 12px 30px rgba(0,0,0,0.1); padding: 10px; z-index: 30;"
        >
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; font-size: 12px; color: var(--text-muted);">
            <span>选择检索范围（可多选）</span>
            <button style="border:0;background:transparent;color:var(--accent);cursor:pointer;font-size:12px;" @click="showKbDropdown = false">完成</button>
          </div>
          <div v-if="!kbs.length" style="font-size: 12px; color: var(--text-muted); padding: 8px 0;">
            暂无知识库，请先到左侧「知识库」创建。
          </div>
          <label
            v-for="kb in kbs"
            :key="kb.id"
            style="display: flex; align-items: center; gap: 8px; padding: 6px 8px; border-radius: 6px; cursor: pointer; font-size: 13px;"
          >
            <input type="checkbox" :checked="selectedKbIds.includes(kb.id)" @change="toggleKbSelection(kb.id)" />
            <span style="flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">{{ kb.name }}</span>
            <span class="badge">{{ kb.kb_type === 'faq' ? 'FAQ' : '文档' }}</span>
          </label>
        </div>
      </div>

      <label style="display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; color: var(--text-secondary); cursor: pointer; margin-left: 6px;">
        <input v-model="enableWebSearch" type="checkbox" />
        <Globe :size="14" /> 空结果时联网兜底
      </label>

      <button class="btn btn-sm" style="margin-left: auto;" @click="showSettings = !showSettings">
        <SlidersHorizontal :size="14" /> 检索与生成参数
      </button>
    </div>

    <!-- Collapsible Session Parameters Panel -->
    <div
      v-if="showSettings"
      style="padding: 14px 24px; background: #fafafa; border-bottom: 1px solid var(--border); display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; font-size: 12.5px;"
    >
      <div>
        <label class="field-label">回答模板</label>
        <select v-model="settings.prompt_template" class="select">
          <option value="party_expert">高校党建专业助手</option>
          <option value="strict_kb">严谨原文问答</option>
          <option value="general_chat">通用智能助手</option>
        </select>
      </div>
      <div>
        <label class="field-label">上下文轮数</label>
        <input v-model.number="settings.max_rounds" type="number" min="0" max="20" class="input" />
      </div>
      <div>
        <label class="field-label">向量阈值</label>
        <input v-model.number="settings.vector_threshold" type="number" min="0" max="1" step="0.05" class="input" />
      </div>
      <div>
        <label class="field-label">关键词阈值</label>
        <input v-model.number="settings.keyword_threshold" type="number" min="0" max="1" step="0.05" class="input" />
      </div>
      <div>
        <label class="field-label">Rerank 模型</label>
        <select v-model="settings.rerank_model_id" class="select">
          <option value="">默认 Rerank</option>
          <option v-for="rm in rerankModels" :key="rm.id" :value="rm.id">{{ rm.name }}</option>
        </select>
      </div>
      <div style="display: flex; flex-direction: column; justify-content: center; gap: 6px;">
        <label><input v-model="settings.enable_query_expansion" type="checkbox" /> 扩展相近问法</label>
        <label><input v-model="settings.enable_rewrite" type="checkbox" /> 多轮问题改写与意图分类</label>
        <label><input v-model="settings.enable_rerank" type="checkbox" :disabled="!rerankModels.length" /> 启用 Rerank 精排</label>
        <label><input v-model="settings.include_wiki" type="checkbox" /> 联合检索 Wiki 维基</label>
        <label><input v-model="settings.include_graph" type="checkbox" /> 联合知识图谱 GraphRAG</label>
      </div>
    </div>

    <!-- Messages Scroll -->
    <div ref="scrollContainer" style="flex: 1; overflow-y: auto; padding: 24px 16px;">
      <div style="max-width: 860px; margin: 0 auto;">
        <!-- Welcome -->
        <div v-if="!messages.length" style="text-align: center; padding: 70px 16px;">
          <div style="width: 52px; height: 52px; border-radius: 14px; background: var(--accent-soft); color: var(--accent); display: grid; place-items: center; margin: 0 auto 16px;">
            <Sparkles :size="24" />
          </div>
          <h2 style="margin: 0 0 8px; font-size: 20px;">高校党建知识问答</h2>
          <p style="margin: 0 auto 24px; max-width: 460px; font-size: 13px; color: var(--text-secondary); line-height: 1.6;">
            系统将按「问题改写与意图识别 → 混合检索（向量 + 全文 BM25）→ Rerank 精排」链路作答；知识库未命中时自动通过联网搜索补充依据。
          </p>
          <div style="display: flex; justify-content: center; gap: 10px; flex-wrap: wrap;">
            <button class="btn btn-sm" @click="question = '发展党员有哪些主要流程？'">发展党员有哪些主要流程？</button>
            <button class="btn btn-sm" @click="question = '预备党员转正需要满足哪些条件和手续？'">预备党员转正需要满足哪些条件和手续？</button>
            <button class="btn btn-sm" @click="question = '三会一课制度的具体内容是什么？'">三会一课制度的具体内容是什么？</button>
          </div>
        </div>

        <!-- Message Items -->
        <div v-for="msg in messages" :key="msg.id" style="margin-bottom: 22px;">
          <!-- User -->
          <div v-if="msg.role === 'user'" style="display: flex; justify-content: flex-end;">
            <div style="max-width: 82%; background: var(--accent-soft); border: 1px solid var(--accent-border); border-radius: 12px; padding: 11px 15px; font-size: 14px; line-height: 1.65; white-space: pre-wrap;">
              <div v-if="msg.attachments?.length" style="display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 6px;">
                <span v-for="att in msg.attachments" :key="att.id" class="badge badge-accent">📎 {{ att.name }}</span>
              </div>
              {{ msg.content }}
            </div>
          </div>

          <!-- Assistant -->
          <div v-else style="display: flex; flex-direction: column; gap: 8px;">
            <div style="display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--accent); font-weight: 600;">
              <span>✦ 知识助手</span>
              <span v-if="msg.rewritten_query && msg.rewritten_query !== ''" class="badge" title="检索改写词">
                检索词：{{ msg.rewritten_query }}
              </span>
              <span v-if="msg.is_fallback" class="badge badge-blue">含联网搜索摘要</span>
            </div>

            <!-- Collapsible Thinking -->
            <div v-if="msg.reasoning_content" style="border: 1px solid var(--border); border-radius: 8px; background: #fafafa; overflow: hidden;">
              <button
                type="button"
                style="width: 100%; border: 0; background: transparent; padding: 7px 12px; display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--text-secondary); cursor: pointer;"
                @click="expandedThink[msg.id] = !expandedThink[msg.id]"
              >
                <ChevronDown v-if="expandedThink[msg.id]" :size="14" />
                <ChevronRight v-else :size="14" />
                <span>思考过程</span>
              </button>
              <div
                v-if="expandedThink[msg.id]"
                style="padding: 8px 12px 10px; border-top: 1px solid var(--border-soft); font-size: 12.5px; color: var(--text-secondary); line-height: 1.6; white-space: pre-wrap;"
              >
                {{ msg.reasoning_content }}
              </div>
            </div>

            <div v-if="stageHint && !msg.content && msg === messages[messages.length - 1]" style="font-size: 13px; color: var(--text-muted);">
              {{ stageHint }}
            </div>

            <div
              v-if="msg.content"
              class="md-body"
              :style="msg.status === 'failed' ? 'color:#dc2626;' : ''"
              @click="onMarkdownClick($event, msg)"
              v-html="renderMarkdown(msg.content)"
            />

            <!-- References -->
            <div v-if="msg.references?.length" style="margin-top: 6px; padding-top: 10px; border-top: 1px solid var(--border-soft);">
              <div style="font-size: 12px; color: var(--text-muted); margin-bottom: 6px;">参考来源（点击卡片查看命中依据原文）</div>
              <div style="display: flex; flex-wrap: wrap; gap: 8px;">
                <button
                  v-for="(rf, ri) in msg.references"
                  :key="ri"
                  class="btn btn-sm"
                  style="max-width: 320px; justify-content: flex-start;"
                  @click="activeRefDetail = { index: ri + 1, ref: rf }"
                >
                  <span class="badge badge-accent">{{ ri + 1 }}</span>
                  <span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">{{ rf.knowledge_title }}</span>
                  <span v-if="rf.scope_label" class="badge">{{ rf.scope_label }}</span>
                  <span v-if="rf.source === 'web'" class="badge badge-blue">联网</span>
                  <span v-else-if="rf.chunk_type === 'wiki'" class="badge badge-blue">Wiki</span>
                  <span v-else-if="rf.match_sources?.includes('graph')" class="badge badge-amber">图谱</span>
                  <span v-else-if="rf.page_no" class="badge">P{{ rf.page_no }}</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- Composer -->
    <div style="padding: 12px 16px 18px; border-top: 1px solid var(--border-soft); background: #fff;">
      <div style="max-width: 860px; margin: 0 auto;">
        <p v-if="statusMsg" style="font-size: 12.5px; color: #dc2626; margin: 0 0 8px;">{{ statusMsg }}</p>

        <div v-if="attachments.length" style="display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 8px;">
          <span v-for="(a, idx) in attachments" :key="a.id" class="badge badge-accent" style="padding: 4px 10px;">
            📎 {{ a.name }}
            <button style="border:0;background:transparent;cursor:pointer;margin-left:4px;" @click="attachments.splice(idx, 1)">×</button>
          </span>
        </div>

        <div style="border: 1px solid var(--border); border-radius: 12px; padding: 10px 12px; background: #fff;">
          <textarea
            id="chatQuestionInput"
            v-model="question"
            rows="2"
            placeholder="输入你的党建业务问题，支持上传图片或文档临时提问…"
            style="width: 100%; border: 0; outline: none; resize: none; font-size: 14px;"
            @keydown="onKeydown"
          ></textarea>
          <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 6px;">
            <div style="display: flex; align-items: center; gap: 8px;">
              <input
                ref="attachInput"
                type="file"
                accept=".pdf,.docx,.xlsx,.csv,.txt,.md,.png,.jpg,.jpeg,.webp"
                hidden
                @change="handleAttachment"
              />
              <button class="btn btn-sm" type="button" :disabled="streaming" @click="attachInput?.click()">
                <Paperclip :size="14" /> 附件/图片
              </button>
              <span style="font-size: 11.5px; color: var(--text-muted);">Enter 发送 · Shift + Enter 换行</span>
            </div>

            <button v-if="streaming" class="btn btn-danger btn-sm" type="button" @click="stopStreaming">
              <Square :size="13" /> 停止生成
            </button>
            <button
              v-else
              id="chatSendBtn"
              class="btn btn-primary btn-sm"
              type="button"
              :disabled="!question.trim()"
              @click="sendQuestion"
            >
              <Send :size="14" /> 发送
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- Reference Detail Modal -->
    <div v-if="activeRefDetail" class="modal-overlay" @click.self="activeRefDetail = null">
      <div class="modal-card narrow">
        <div class="modal-head">
          <h3>〔资料{{ activeRefDetail.index }}〕{{ activeRefDetail.ref.knowledge_title }}</h3>
          <button class="icon-btn" @click="activeRefDetail = null"><X :size="18" /></button>
        </div>
        <div class="modal-body">
          <div style="display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 12px;">
            <span v-if="activeRefDetail.ref.scope_label" class="badge badge-green">{{ activeRefDetail.ref.scope_label }}</span>
            <span v-if="activeRefDetail.ref.kb_name" class="badge badge-accent">{{ activeRefDetail.ref.kb_name }}</span>
            <span v-if="activeRefDetail.ref.page_no" class="badge">第 {{ activeRefDetail.ref.page_no }} 页</span>
            <span v-if="activeRefDetail.ref.section_title" class="badge">{{ activeRefDetail.ref.section_title }}</span>
            <span v-if="activeRefDetail.ref.final_score" class="badge badge-green">
              综合分 {{ activeRefDetail.ref.final_score.toFixed(4) }}
            </span>
          </div>
          <div style="font-size: 13.5px; line-height: 1.7; white-space: pre-wrap;">
            {{ activeRefDetail.ref.content }}
          </div>
          <div v-if="activeRefDetail.ref.url" style="margin-top: 14px;">
            <a :href="activeRefDetail.ref.url" target="_blank" rel="noopener noreferrer" class="btn btn-sm">
              <ExternalLink :size="13" /> 打开原始网页
            </a>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
