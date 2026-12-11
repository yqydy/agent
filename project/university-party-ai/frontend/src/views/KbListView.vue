<script setup lang="ts">
import { ref, computed } from 'vue';
import {
  Plus,
  Search,
  Pin,
  Trash2,
  BookOpen,
  MessageCircleQuestion,
  Folder,
  FileText,
  Settings,
  Database,
} from 'lucide-vue-next';
import { api, type KnowledgeBase, type ModelConfig, type ModelType } from '../api/client';
import KbEditorModal from '../components/KbEditorModal.vue';

const props = defineProps<{
  kbs: KnowledgeBase[];
  models: ModelConfig[];
}>();

const emit = defineEmits<{
  (e: 'open-kb', kbId: string): void;
  (e: 'refresh'): void;
  (e: 'open-models', tab?: ModelType): void;
}>();

const searchText = ref('');
const sortBy = ref<'updated' | 'name'>('updated');
const showEditor = ref(false);
const editingKb = ref<KnowledgeBase | null>(null);

const displayedKbs = computed(() => {
  const q = searchText.value.trim().toLowerCase();
  const list = props.kbs.filter((kb) => {
    if (q && !kb.name.toLowerCase().includes(q) && !kb.description.toLowerCase().includes(q)) return false;
    return true;
  });
  return [...list].sort((a, b) => {
    if (a.is_pinned !== b.is_pinned) return a.is_pinned ? -1 : 1;
    if (sortBy.value === 'name') return a.name.localeCompare(b.name, 'zh-CN');
    return b.updated_at.localeCompare(a.updated_at);
  });
});

function openCreate() {
  editingKb.value = null;
  showEditor.value = true;
}

function openSettings(e: Event, kb: KnowledgeBase) {
  e.stopPropagation();
  editingKb.value = kb;
  showEditor.value = true;
}

function onEditorSaved(saved: KnowledgeBase) {
  const wasCreate = !editingKb.value;
  showEditor.value = false;
  editingKb.value = null;
  emit('refresh');
  if (wasCreate) emit('open-kb', saved.id);
}

async function togglePin(e: Event, kb: KnowledgeBase) {
  e.stopPropagation();
  await api(`/api/kbs/${kb.id}/pin`, { method: 'POST' });
  emit('refresh');
}

async function removeKb(e: Event, kb: KnowledgeBase) {
  e.stopPropagation();
  if (!confirm(`确定删除知识库“${kb.name}”及其全部文档与索引数据？`)) return;
  await api(`/api/kbs/${kb.id}`, { method: 'DELETE' });
  emit('refresh');
}
</script>

<template>
  <div style="padding: 24px 32px; overflow-y: auto; flex: 1;">
    <!-- Top Header (1:1 Screenshot 1) -->
    <div style="display: flex; justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; margin-bottom: 24px;">
      <div>
        <div style="display: flex; align-items: center; gap: 8px;">
          <Database :size="19" style="color: var(--text-main);" />
          <h2 style="margin: 0; font-size: 20px; font-weight: 700;">知识库</h2>
        </div>
        <p style="margin: 4px 0 0; font-size: 12.5px; color: var(--text-muted);">
          管理和组织您的知识库，支持文档型和问答型知识库
        </p>
      </div>

      <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
        <div style="position: relative; width: 196px;">
          <Search :size="14" style="position: absolute; left: 10px; top: 9px; color: var(--text-muted);" />
          <input v-model="searchText" class="input" style="padding-left: 30px; height: 33px;" placeholder="搜索..." />
        </div>
        <select v-model="sortBy" class="select" style="width: 140px; height: 33px; padding: 4px 10px;">
          <option value="updated">排序: 最近更新</option>
          <option value="name">排序: 名称</option>
        </select>
        <button id="createKbBtn" class="btn btn-primary" style="height: 33px;" @click="openCreate">
          <Plus :size="15" /> 新建知识库
        </button>
      </div>
    </div>

    <!-- Clean Empty State (Screenshot 2) -->
    <div
      v-if="!displayedKbs.length"
      style="display: flex; flex-direction: column; align-items: center; justify-content: center; height: calc(100vh - 200px); color: var(--text-muted);"
    >
      <div style="width: 48px; height: 48px; border-radius: 50%; background: var(--bg-subtle); display: grid; place-items: center; margin-bottom: 12px;">
        <Database :size="22" style="color: #9ca3af;" />
      </div>
      <div style="font-size: 14px; font-weight: 600; color: var(--text-secondary); margin-bottom: 14px;">暂无知识库</div>
      <button class="btn btn-primary btn-sm" @click="openCreate"><Plus :size="14" /> 新建知识库</button>
    </div>

    <!-- Clean Card Grid (Screenshot 1) -->
    <div v-else style="display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 16px;">
      <div
        v-for="kb in displayedKbs"
        :key="kb.id"
        class="kb-card"
        @click="emit('open-kb', kb.id)"
      >
        <div>
          <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px;">
            <div style="display: flex; align-items: center; gap: 7px; min-width: 0;">
              <Folder v-if="kb.kb_type === 'document'" :size="15" style="color: var(--text-secondary); flex-shrink: 0;" />
              <MessageCircleQuestion v-else :size="15" style="color: var(--text-secondary); flex-shrink: 0;" />
              <span style="font-size: 14.5px; font-weight: 600; color: var(--text-main); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">
                {{ kb.name }}
              </span>
            </div>
            <div class="kb-card-actions">
              <button class="mini-icon-btn" :title="kb.is_pinned ? '取消置顶' : '置顶'" @click="togglePin($event, kb)">
                <Pin :size="13" :style="kb.is_pinned ? 'color: var(--accent)' : ''" />
              </button>
              <button class="mini-icon-btn" title="知识库设置" @click="openSettings($event, kb)">
                <Settings :size="13" />
              </button>
              <button class="mini-icon-btn" title="删除" @click="removeKb($event, kb)">
                <Trash2 :size="13" />
              </button>
            </div>
          </div>

          <p style="margin: 0; font-size: 12px; color: var(--text-muted); line-height: 1.55; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; min-height: 37px;">
            {{ kb.description || '暂无描述' }}
          </p>
        </div>

        <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 14px; font-size: 12px; color: var(--text-muted);">
          <span style="display: inline-flex; align-items: center; gap: 5px;">
            <FileText :size="13" />
            {{ kb.kb_type === 'faq' ? `${kb.chunk_count} 条问答` : `${kb.document_count} 个文档` }}
          </span>
          <span style="display: inline-flex; align-items: center; gap: 6px;">
            <span v-if="kb.indexing_config?.wiki_enabled" title="已启用 Wiki"><BookOpen :size="13" /></span>
            <span v-if="!kb.readiness?.ready" style="color: #d97706; font-size: 11px;">待配模型</span>
          </span>
        </div>
      </div>
    </div>

    <KbEditorModal
      v-if="showEditor"
      :models="models"
      :initial-kb="editingKb"
      @close="showEditor = false; editingKb = null"
      @saved="onEditorSaved"
      @open-models="(tab) => emit('open-models', tab)"
      @reindexed="emit('refresh')"
    />
  </div>
</template>

<style scoped>
.kb-card {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px;
  background: #fff;
  cursor: pointer;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  min-height: 126px;
}

.kb-card:hover {
  border-color: var(--accent-border);
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.05);
}

.kb-card-actions {
  display: flex;
  gap: 2px;
  opacity: 0;
  transition: opacity 0.12s ease;
}

.kb-card:hover .kb-card-actions {
  opacity: 1;
}
</style>
