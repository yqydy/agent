<script setup lang="ts">
import { ref, onMounted } from 'vue';
import { CheckCircle2, AlertCircle, Settings, X } from 'lucide-vue-next';
import Sidebar from './components/Sidebar.vue';
import ModelSettingsModal from './components/ModelSettingsModal.vue';
import ChatView from './views/ChatView.vue';
import KbListView from './views/KbListView.vue';
import KbDetailView from './views/KbDetailView.vue';
import {
  api,
  type ChatSession,
  type KnowledgeBase,
  type ModelConfig,
  type ModelType,
  type SystemReadiness,
} from './api/client';

const activeTab = ref<'chat' | 'kb'>('chat');
const activeKbId = ref('');
const activeSession = ref<ChatSession | null>(null);
const sessions = ref<ChatSession[]>([]);
const kbs = ref<KnowledgeBase[]>([]);
const models = ref<ModelConfig[]>([]);
const readiness = ref<SystemReadiness | null>(null);
const dismissGuide = ref(false);
const showModelModal = ref(false);
const modelModalTab = ref<ModelType>('chat');
const backendOnline = ref(false);
const websearchOnline = ref(false);

async function loadHealthAndReadiness() {
  try {
    const [h, r] = await Promise.all([
      api<{ status: string; websearch_online: boolean }>('/api/health'),
      api<SystemReadiness>('/api/system/readiness'),
    ]);
    backendOnline.value = h.status === 'ok';
    websearchOnline.value = Boolean(h.websearch_online);
    readiness.value = r;
  } catch {
    backendOnline.value = false;
    websearchOnline.value = false;
  }
}

async function loadModels() {
  models.value = await api<ModelConfig[]>('/api/models');
  await loadHealthAndReadiness();
}

async function loadKbs() {
  kbs.value = await api<KnowledgeBase[]>('/api/kbs');
}

async function loadSessions() {
  sessions.value = await api<ChatSession[]>('/api/sessions');
}

function openModels(tab?: ModelType) {
  modelModalTab.value = tab || (readiness.value && !readiness.value.has_chat_model ? 'chat' : !readiness.value?.has_embedding_model ? 'embedding' : 'chat');
  showModelModal.value = true;
}

function handleNewChat() {
  activeTab.value = 'chat';
  activeSession.value = null;
  localStorage.removeItem('party-ai-active-session');
}

async function handleOpenSession(id: string) {
  const detail = await api<ChatSession>(`/api/sessions/${id}`);
  activeSession.value = detail;
  activeTab.value = 'chat';
  localStorage.setItem('party-ai-active-session', id);
}

async function handlePinSession(item: ChatSession) {
  await api(`/api/sessions/${item.id}`, {
    method: 'PATCH',
    body: JSON.stringify({ is_pinned: !item.is_pinned }),
  });
  await loadSessions();
}

async function handleRenameSession(id: string, title: string) {
  await api(`/api/sessions/${id}`, {
    method: 'PATCH',
    body: JSON.stringify({ title }),
  });
  await loadSessions();
  if (activeSession.value?.id === id) {
    activeSession.value = { ...activeSession.value, title };
  }
}

async function handleDeleteSession(item: ChatSession) {
  if (!confirm(`确定删除对话“${item.title}”？`)) return;
  await api(`/api/sessions/${item.id}`, { method: 'DELETE' });
  if (activeSession.value?.id === item.id) {
    handleNewChat();
  }
  await loadSessions();
}

async function handleSessionCreated(s: ChatSession) {
  activeSession.value = s;
  localStorage.setItem('party-ai-active-session', s.id);
  await loadSessions();
}

onMounted(async () => {
  await Promise.all([loadHealthAndReadiness(), loadModels(), loadKbs(), loadSessions()]);
  const saved = localStorage.getItem('party-ai-active-session');
  if (saved && sessions.value.some((s) => s.id === saved)) {
    await handleOpenSession(saved);
  }
});
</script>

<template>
  <div class="app-shell">
    <Sidebar
      :active-tab="activeTab"
      :sessions="sessions"
      :active-session-id="activeSession?.id || ''"
      :websearch-online="websearchOnline"
      :backend-online="backendOnline"
      :busy="false"
      @select-tab="(tab) => { activeTab = tab; if (tab === 'kb') activeKbId = ''; }"
      @new-chat="handleNewChat"
      @open-session="handleOpenSession"
      @pin-session="handlePinSession"
      @rename-session="handleRenameSession"
      @delete-session="handleDeleteSession"
      @open-models="openModels()"
    />

    <main class="workspace-main">
      <!-- Pre-use Onboarding Readiness Banner -->
      <div
        v-if="readiness && (!readiness.ready_for_chat || !readiness.ready_for_kb) && !dismissGuide"
        style="padding: 10px 24px; background: #fffbeb; border-bottom: 1px solid #fde68a; display: flex; align-items: center; gap: 14px; flex-wrap: wrap; font-size: 12.5px; color: #92400e;"
      >
        <strong>使用前初始化准备：</strong>
        <span style="display: inline-flex; align-items: center; gap: 4px;">
          <CheckCircle2 v-if="readiness.has_chat_model" :size="14" style="color: var(--green);" />
          <AlertCircle v-else :size="14" style="color: #d97706;" />
          对话模型 {{ readiness.has_chat_model ? '已就绪' : '待配置' }}
        </span>
        <span style="display: inline-flex; align-items: center; gap: 4px;">
          <CheckCircle2 v-if="readiness.has_embedding_model" :size="14" style="color: var(--green);" />
          <AlertCircle v-else :size="14" style="color: #d97706;" />
          向量模型 (Embedding) {{ readiness.has_embedding_model ? '已就绪' : '待配置' }}
        </span>
        <span style="display: inline-flex; align-items: center; gap: 4px;">
          <CheckCircle2 :size="14" style="color: var(--green);" />
          离线 RapidOCR 已内置
        </span>
        <span style="display: inline-flex; align-items: center; gap: 4px;">
          <CheckCircle2 v-if="readiness.websearch_online" :size="14" style="color: var(--green);" />
          <AlertCircle v-else :size="14" style="color: #94a3b8;" />
          联网搜索 {{ readiness.websearch_online ? '在线' : '未启动' }}
        </span>
        <div style="margin-left: auto; display: flex; align-items: center; gap: 8px;">
          <button class="btn btn-primary btn-sm" @click="openModels()">
            <Settings :size="13" /> 立即配置模型
          </button>
          <button class="mini-icon-btn" title="暂不提示" @click="dismissGuide = true"><X :size="14" /></button>
        </div>
      </div>

      <ChatView
        v-if="activeTab === 'chat'"
        :kbs="kbs"
        :models="models"
        :session="activeSession"
        @session-created="handleSessionCreated"
        @sessions-changed="loadSessions"
      />
      <KbDetailView
        v-else-if="activeTab === 'kb' && activeKbId"
        :kb-id="activeKbId"
        :models="models"
        @back="activeKbId = ''; loadKbs()"
        @updated="loadKbs"
        @open-models="openModels"
      />
      <KbListView
        v-else
        :kbs="kbs"
        :models="models"
        @open-kb="(id) => activeKbId = id"
        @refresh="loadKbs"
        @open-models="openModels"
      />
    </main>

    <ModelSettingsModal
      v-if="showModelModal"
      :models="models"
      :initial-tab="modelModalTab"
      @close="showModelModal = false"
      @updated="loadModels(); loadKbs()"
    />
  </div>
</template>
