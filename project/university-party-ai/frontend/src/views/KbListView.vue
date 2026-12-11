<script setup lang="ts">
import { ref, computed } from 'vue';
import { Plus, Search, Pin, Trash2, BookOpen, MessageCircleQuestion, AlertTriangle } from 'lucide-vue-next';
import { api, type KnowledgeBase, type KbType, type ModelConfig, type ModelType } from '../api/client';
import KbInitWizardModal from '../components/KbInitWizardModal.vue';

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
const filterType = ref<'all' | KbType>('all');
const sortBy = ref<'updated' | 'name'>('updated');
const showWizard = ref(false);

const displayedKbs = computed(() => {
  const q = searchText.value.trim().toLowerCase();
  const list = props.kbs.filter((kb) => {
    if (filterType.value !== 'all' && kb.kb_type !== filterType.value) return false;
    if (q && !kb.name.toLowerCase().includes(q) && !kb.description.toLowerCase().includes(q)) return false;
    return true;
  });
  return [...list].sort((a, b) => {
    if (a.is_pinned !== b.is_pinned) return a.is_pinned ? -1 : 1;
    if (sortBy.value === 'name') return a.name.localeCompare(b.name, 'zh-CN');
    return b.updated_at.localeCompare(a.updated_at);
  });
});

function onWizardSaved(created: KnowledgeBase) {
  showWizard.value = false;
  emit('refresh');
  emit('open-kb', created.id);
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
  <div style="padding: 28px 36px; overflow-y: auto; flex: 1;">
    <div style="display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; margin-bottom: 22px;">
      <div>
        <h2 style="margin: 0; font-size: 22px; font-weight: 700;">知识库</h2>
        <p style="margin: 6px 0 0; font-size: 13px; color: var(--text-secondary);">
          管理和组织您的知识库，支持文档型、问答型、Wiki 维基、知识图谱、多模态 OCR 与检索测试。
        </p>
      </div>

      <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
        <div style="position: relative; width: 220px;">
          <Search :size="14" style="position: absolute; left: 10px; top: 10px; color: var(--text-muted);" />
          <input v-model="searchText" class="input" style="padding-left: 30px;" placeholder="搜索知识库…" />
        </div>
        <select v-model="filterType" class="select" style="width: 120px;">
          <option value="all">全部类型</option>
          <option value="document">文档型</option>
          <option value="faq">问答型</option>
        </select>
        <select v-model="sortBy" class="select" style="width: 120px;">
          <option value="updated">最近更新</option>
          <option value="name">按名称</option>
        </select>
        <button id="createKbBtn" class="btn btn-primary" @click="showWizard = true">
          <Plus :size="15" /> 新建知识库
        </button>
      </div>
    </div>

    <div
      v-if="!displayedKbs.length"
      style="text-align: center; padding: 70px 20px; border: 1px dashed var(--border); border-radius: 14px; color: var(--text-muted);"
    >
      <p style="margin: 0 0 14px; font-size: 14px;">暂无知识库，点击右上角「新建知识库」通过初始化向导快速创建。</p>
      <button class="btn btn-primary" @click="showWizard = true"><Plus :size="15" /> 初始化第一个知识库</button>
    </div>

    <div v-else style="display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); gap: 16px;">
      <div
        v-for="kb in displayedKbs"
        :key="kb.id"
        style="border: 1px solid var(--border); border-radius: 12px; padding: 18px; background: #fff; cursor: pointer; transition: border-color 0.15s, box-shadow 0.15s; display: flex; flex-direction: column; justify-content: space-between; min-height: 156px;"
        class="kb-card"
        @click="emit('open-kb', kb.id)"
      >
        <div>
          <div style="display: flex; justify-content: space-between; align-items: start; gap: 8px; margin-bottom: 10px;">
            <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
              <span class="badge" :class="kb.kb_type === 'faq' ? 'badge-blue' : 'badge-accent'">
                <MessageCircleQuestion v-if="kb.kb_type === 'faq'" :size="12" />
                <BookOpen v-else :size="12" />
                {{ kb.kb_type === 'faq' ? '问答型' : '文档型' }}
              </span>
              <span v-if="kb.is_pinned" class="badge badge-amber">已置顶</span>
              <span v-if="!kb.readiness?.ready" class="badge badge-amber" :title="kb.readiness?.missing?.join('；')">
                <AlertTriangle :size="11" /> 待配置模型
              </span>
            </div>
            <div style="display: flex; gap: 4px;">
              <button class="mini-icon-btn" :title="kb.is_pinned ? '取消置顶' : '置顶'" @click="togglePin($event, kb)">
                <Pin :size="14" :style="kb.is_pinned ? 'color: var(--accent)' : ''" />
              </button>
              <button class="mini-icon-btn" title="删除知识库" @click="removeKb($event, kb)">
                <Trash2 :size="14" />
              </button>
            </div>
          </div>

          <h3 style="margin: 0 0 6px; font-size: 16px; font-weight: 600;">{{ kb.name }}</h3>
          <p style="margin: 0; font-size: 12.5px; color: var(--text-secondary); line-height: 1.5; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;">
            {{ kb.description || '暂无简介' }}
          </p>
        </div>

        <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 16px; padding-top: 10px; border-top: 1px solid var(--border-soft); font-size: 12px; color: var(--text-muted);">
          <span>
            {{ kb.kb_type === 'faq' ? `${kb.chunk_count} 问答` : `${kb.document_count} 文档 · ${kb.chunk_count} 分段` }}
            <template v-if="kb.wiki_page_count"> · {{ kb.wiki_page_count }} Wiki</template>
            <template v-if="kb.graph_entity_count"> · {{ kb.graph_entity_count }} 图谱</template>
          </span>
          <span>{{ new Date(kb.updated_at).toLocaleDateString() }}</span>
        </div>
      </div>
    </div>

    <KbInitWizardModal
      v-if="showWizard"
      :models="models"
      @close="showWizard = false"
      @saved="onWizardSaved"
      @open-models="(tab) => emit('open-models', tab)"
    />
  </div>
</template>

<style scoped>
.kb-card:hover {
  border-color: var(--accent-border) !important;
  box-shadow: 0 6px 20px rgba(180, 40, 40, 0.06);
}
</style>
