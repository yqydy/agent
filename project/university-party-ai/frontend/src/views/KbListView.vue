<script setup lang="ts">
import { ref, computed } from 'vue';
import { Plus, Search, Pin, Trash2, BookOpen, MessageCircleQuestion, X } from 'lucide-vue-next';
import { api, type KnowledgeBase, type KbType, type ModelConfig } from '../api/client';

const props = defineProps<{
  kbs: KnowledgeBase[];
  models: ModelConfig[];
}>();

const emit = defineEmits<{
  (e: 'open-kb', kbId: string): void;
  (e: 'refresh'): void;
}>();

const searchText = ref('');
const filterType = ref<'all' | KbType>('all');
const sortBy = ref<'updated' | 'name'>('updated');
const showCreate = ref(false);

const newName = ref('');
const newDesc = ref('');
const newType = ref<KbType>('document');
const newEmbId = ref('');
const newChatId = ref('');
const newOcrEngine = ref<'rapidocr' | 'vlm' | 'disabled'>('rapidocr');
const newQGen = ref(false);
const creating = ref(false);
const errorMsg = ref('');

const embeddingModels = computed(() => props.models.filter((m) => m.type === 'embedding'));
const chatModels = computed(() => props.models.filter((m) => m.type === 'chat'));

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

function openCreateModal() {
  newName.value = '';
  newDesc.value = '';
  newType.value = 'document';
  newEmbId.value = embeddingModels.value.find((m) => m.is_default)?.id || embeddingModels.value[0]?.id || '';
  newChatId.value = chatModels.value.find((m) => m.is_default)?.id || chatModels.value[0]?.id || '';
  newOcrEngine.value = 'rapidocr';
  newQGen.value = false;
  errorMsg.value = '';
  showCreate.value = true;
}

async function submitCreate() {
  creating.value = true;
  errorMsg.value = '';
  try {
    const created = await api<KnowledgeBase>('/api/kbs', {
      method: 'POST',
      body: JSON.stringify({
        name: newName.value,
        description: newDesc.value,
        kb_type: newType.value,
        embedding_model_id: newEmbId.value,
        chat_model_id: newChatId.value,
        ocr_config: { engine: newOcrEngine.value, vlm_model_id: '' },
        question_gen_config: { enabled: newQGen.value, question_count: 3 },
      }),
    });
    showCreate.value = false;
    emit('refresh');
    emit('open-kb', created.id);
  } catch (e) {
    errorMsg.value = (e as Error).message;
  } finally {
    creating.value = false;
  }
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
    <!-- Header -->
    <div style="display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; margin-bottom: 22px;">
      <div>
        <h2 style="margin: 0; font-size: 22px; font-weight: 700;">知识库</h2>
        <p style="margin: 6px 0 0; font-size: 13px; color: var(--text-secondary);">
          管理和组织您的知识库，支持文档型与问答型知识库、双模 OCR 解析与检索测试。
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
        <button id="createKbBtn" class="btn btn-primary" @click="openCreateModal">
          <Plus :size="15" /> 新建知识库
        </button>
      </div>
    </div>

    <!-- Empty state -->
    <div
      v-if="!displayedKbs.length"
      style="text-align: center; padding: 70px 20px; border: 1px dashed var(--border); border-radius: 14px; color: var(--text-muted);"
    >
      <p style="margin: 0 0 14px; font-size: 14px;">暂无知识库，点击右上角「新建知识库」开始上传党务资料。</p>
      <button class="btn btn-primary" @click="openCreateModal"><Plus :size="15" /> 创建第一个知识库</button>
    </div>

    <!-- Card Grid -->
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
            <div style="display: flex; align-items: center; gap: 8px;">
              <span class="badge" :class="kb.kb_type === 'faq' ? 'badge-blue' : 'badge-accent'">
                <MessageCircleQuestion v-if="kb.kb_type === 'faq'" :size="12" />
                <BookOpen v-else :size="12" />
                {{ kb.kb_type === 'faq' ? '问答型' : '文档型' }}
              </span>
              <span v-if="kb.is_pinned" class="badge badge-amber">已置顶</span>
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
          <span>{{ kb.kb_type === 'faq' ? `${kb.chunk_count} 条问答` : `${kb.document_count} 个文档 · ${kb.chunk_count} 个分段` }}</span>
          <span>{{ new Date(kb.updated_at).toLocaleDateString() }}</span>
        </div>
      </div>
    </div>

    <!-- Create KB Modal -->
    <div v-if="showCreate" class="modal-overlay" @click.self="showCreate = false">
      <div class="modal-card narrow">
        <div class="modal-head">
          <h3>新建知识库</h3>
          <button class="icon-btn" @click="showCreate = false"><X :size="18" /></button>
        </div>
        <form class="modal-body" style="display: grid; gap: 14px;" @submit.prevent="submitCreate">
          <div>
            <label class="field-label">知识库名称</label>
            <input v-model.trim="newName" class="input" required placeholder="例如：高校基层党建制度库" />
          </div>
          <div>
            <label class="field-label">知识库类型</label>
            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px;">
              <label style="border: 1px solid var(--border); border-radius: 8px; padding: 10px; cursor: pointer; display: flex; gap: 8px; align-items: start;" :style="newType === 'document' ? 'border-color:var(--accent);background:var(--accent-soft);' : ''">
                <input v-model="newType" type="radio" value="document" />
                <div>
                  <strong style="font-size: 13px; display: block;">文档型知识库</strong>
                  <span style="font-size: 11.5px; color: var(--text-secondary);">上传 PDF/Word/表格/图片并自动切片</span>
                </div>
              </label>
              <label style="border: 1px solid var(--border); border-radius: 8px; padding: 10px; cursor: pointer; display: flex; gap: 8px; align-items: start;" :style="newType === 'faq' ? 'border-color:var(--accent);background:var(--accent-soft);' : ''">
                <input v-model="newType" type="radio" value="faq" />
                <div>
                  <strong style="font-size: 13px; display: block;">问答型知识库 (FAQ)</strong>
                  <span style="font-size: 11.5px; color: var(--text-secondary);">标准问、相似问与标准答精准匹配</span>
                </div>
              </label>
            </div>
          </div>
          <div>
            <label class="field-label">简介说明</label>
            <textarea v-model="newDesc" rows="2" class="textarea" placeholder="描述收录资料范围、适用学校或学年…"></textarea>
          </div>
          <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px;">
            <div>
              <label class="field-label">向量模型 (Embedding)</label>
              <select v-model="newEmbId" class="select">
                <option value="">跟随系统默认</option>
                <option v-for="m in embeddingModels" :key="m.id" :value="m.id">{{ m.name }}</option>
              </select>
            </div>
            <div>
              <label class="field-label">解析 OCR 引擎</label>
              <select v-model="newOcrEngine" class="select">
                <option value="rapidocr">本地离线 RapidOCR（推荐）</option>
                <option value="vlm">视觉大模型 VLM API</option>
                <option value="disabled">关闭图片/扫描件 OCR</option>
              </select>
            </div>
          </div>
          <label v-if="newType === 'document'" style="display: flex; align-items: center; gap: 8px; font-size: 12.5px; cursor: pointer;">
            <input v-model="newQGen" type="checkbox" />
            启用「问题生成增强」（入库时用对话模型为每段生成检索问句，提升召回率）
          </label>
          <p v-if="errorMsg" style="color: #dc2626; font-size: 12.5px; margin: 0;">{{ errorMsg }}</p>
          <div class="modal-foot" style="padding: 12px 0 0; border-top: 1px solid var(--border);">
            <button type="button" class="btn" @click="showCreate = false">取消</button>
            <button type="submit" class="btn btn-primary" :disabled="creating">{{ creating ? '创建中…' : '确认创建' }}</button>
          </div>
        </form>
      </div>
    </div>
  </div>
</template>

<style scoped>
.kb-card:hover {
  border-color: var(--accent-border) !important;
  box-shadow: 0 6px 20px rgba(180, 40, 40, 0.06);
}
</style>
