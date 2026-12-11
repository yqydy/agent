<script setup lang="ts">
import { ref, onMounted } from 'vue';
import Sidebar from './components/Sidebar.vue';
import ModelSettingsModal from './components/ModelSettingsModal.vue';
import ChatView from './views/ChatView.vue';
import KbListView from './views/KbListView.vue';
import KbDetailView from './views/KbDetailView.vue';
import { api, type ChatSession, type KnowledgeBase, type ModelConfig } from './api/client';

const activeTab = ref<'chat' | 'kb'>('chat');
const activeKbId = ref('');
const activeSession = ref<ChatSession | null>(null);
const sessions = ref<ChatSession[]>([]);
const kbs = ref<KnowledgeBase[]>([]);
const models = ref<ModelConfig[]>([]);
const showModelModal = ref(false);
const backendOnline = ref(false);
const websearchOnline = ref(false);

async function loadHealth() {
  try {
    const h = await api<{ status: string; websearch_online: boolean }>('/api/health');
    backendOnline.value = h.status === 'ok';
    websearchOnline.value = Boolean(h.websearch_online);
  } catch {
    backendOnline.value = false;
    websearchOnline.value = false;
  }
}

async function loadModels() {
  models.value = await api<ModelConfig[]>('/api/models');
}

async function loadKbs() {
  kbs.value = await api<KnowledgeBase[]>('/api/kbs');
}

async function loadSessions() {
  sessions.value = await api<ChatSession[]>('/api/sessions');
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
  await Promise.all([loadHealth(), loadModels(), loadKbs(), loadSessions()]);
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
      @open-models="showModelModal = true"
    />

    <main class="workspace-main">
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
      />
      <KbListView
        v-else
        :kbs="kbs"
        :models="models"
        @open-kb="(id) => activeKbId = id"
        @refresh="loadKbs"
      />
    </main>

    <ModelSettingsModal
      v-if="showModelModal"
      :models="models"
      @close="showModelModal = false"
      @updated="loadModels"
    />
  </div>
</template>
