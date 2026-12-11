<script setup lang="ts">
import { ref } from 'vue';
import {
  MessageSquarePlus,
  Database,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  Pin,
  Trash2,
  Pencil,
  Check,
  X,
} from 'lucide-vue-next';
import type { ChatSession } from '../api/client';

const props = defineProps<{
  activeTab: 'chat' | 'kb';
  sessions: ChatSession[];
  activeSessionId: string;
  websearchOnline: boolean;
  backendOnline: boolean;
  busy: boolean;
}>();

const emit = defineEmits<{
  (e: 'select-tab', tab: 'chat' | 'kb'): void;
  (e: 'new-chat'): void;
  (e: 'open-session', id: string): void;
  (e: 'pin-session', item: ChatSession): void;
  (e: 'rename-session', id: string, title: string): void;
  (e: 'delete-session', item: ChatSession): void;
  (e: 'open-models'): void;
}>();

const collapsed = ref(false);
const editingId = ref('');
const editingTitle = ref('');

function startEdit(item: ChatSession) {
  editingId.value = item.id;
  editingTitle.value = item.title;
}

function saveEdit(id: string) {
  const val = editingTitle.value.trim();
  if (val) emit('rename-session', id, val);
  editingId.value = '';
}
</script>

<template>
  <aside :class="['sidebar', { collapsed }]">
    <div class="brand-bar">
      <div class="brand-left" v-show="!collapsed">
        <span class="brand-badge">党</span>
        <span class="brand-title">高校党建知识库</span>
      </div>
      <button class="icon-btn" :title="collapsed ? '展开侧栏' : '收起侧栏'" @click="collapsed = !collapsed">
        <PanelLeftOpen v-if="collapsed" :size="17" />
        <PanelLeftClose v-else :size="17" />
      </button>
    </div>

    <nav class="nav-group" aria-label="主导航">
      <button
        id="navNewChat"
        :class="['nav-item', { active: activeTab === 'chat' && !activeSessionId }]"
        :disabled="busy"
        @click="emit('new-chat')"
      >
        <MessageSquarePlus :size="18" />
        <span v-show="!collapsed">新对话</span>
      </button>
      <button
        id="navKnowledge"
        :class="['nav-item', { active: activeTab === 'kb' }]"
        @click="emit('select-tab', 'kb')"
      >
        <Database :size="18" />
        <span v-show="!collapsed">知识库</span>
      </button>
    </nav>

    <template v-if="!collapsed">
      <div class="sidebar-section-label">最近对话</div>
      <div class="session-scroll">
        <div
          v-if="!sessions.length"
          style="padding: 12px 10px; font-size: 12px; color: var(--text-muted);"
        >
          暂无历史对话
        </div>
        <div
          v-for="item in sessions"
          :key="item.id"
          :class="['session-item', { active: activeTab === 'chat' && item.id === activeSessionId }]"
        >
          <template v-if="editingId === item.id">
            <input
              v-model="editingTitle"
              class="input"
              style="padding: 4px 7px; font-size: 12px;"
              @keydown.enter="saveEdit(item.id)"
              @keydown.esc="editingId = ''"
            />
            <button class="mini-icon-btn" @click="saveEdit(item.id)"><Check :size="13" /></button>
            <button class="mini-icon-btn" @click="editingId = ''"><X :size="13" /></button>
          </template>
          <template v-else>
            <button
              class="session-title-btn"
              :title="item.title"
              :disabled="busy"
              @click="emit('open-session', item.id)"
            >
              <Pin v-if="item.is_pinned" :size="11" style="margin-right: 4px; color: var(--accent);" />
              {{ item.title }}
            </button>
            <div class="session-actions">
              <button class="mini-icon-btn" :title="item.is_pinned ? '取消置顶' : '置顶'" @click="emit('pin-session', item)">
                <Pin :size="12" />
              </button>
              <button class="mini-icon-btn" title="重命名" @click="startEdit(item)">
                <Pencil :size="12" />
              </button>
              <button class="mini-icon-btn" title="删除" :disabled="busy" @click="emit('delete-session', item)">
                <Trash2 :size="12" />
              </button>
            </div>
          </template>
        </div>
      </div>
    </template>

    <div class="sidebar-footer">
      <button id="openModelSettings" class="nav-item" @click="emit('open-models')">
        <Settings :size="17" />
        <span v-show="!collapsed">模型设置</span>
      </button>
      <div v-if="!collapsed" class="status-pills">
        <span><i :class="['status-dot', { online: backendOnline }]"></i>本机服务</span>
        <span title="open-websearch (127.0.0.1:8317)">
          <i :class="['status-dot', { online: websearchOnline }]"></i>联网搜索
        </span>
      </div>
    </div>
  </aside>
</template>
