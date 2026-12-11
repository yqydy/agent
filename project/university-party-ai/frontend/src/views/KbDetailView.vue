<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, watch } from 'vue';
import {
  ArrowLeft,
  Upload,
  Globe,
  FilePlus2,
  RefreshCw,
  Download,
  Trash2,
  Layers,
  Tag,
  FlaskConical,
  Settings2,
  FileText,
  X,
  MessageCircleQuestion,
} from 'lucide-vue-next';
import { api, type DocumentItem, type KnowledgeBase, type ModelConfig } from '../api/client';
import ChunkPanel from '../components/ChunkPanel.vue';
import RetrieveTestPanel from '../components/RetrieveTestPanel.vue';
import FaqPanel from '../components/FaqPanel.vue';

const props = defineProps<{
  kbId: string;
  models: ModelConfig[];
}>();

const emit = defineEmits<{
  (e: 'back'): void;
  (e: 'updated'): void;
}>();

const kb = ref<KnowledgeBase | null>(null);
const documents = ref<DocumentItem[]>([]);
const activeTab = ref<'docs' | 'chunks' | 'retrieve' | 'settings'>('docs');
const selectedChunkDocId = ref('');
const filterTagId = ref('');
const searchDoc = ref('');
const statusMsg = ref('');
const dragging = ref(false);
const uploadInput = ref<HTMLInputElement | null>(null);

// Modals
const showUrlModal = ref(false);
const urlInput = ref('');
const urlTitle = ref('');
const showManualModal = ref(false);
const manualTitle = ref('');
const manualContent = ref('');
const showTagModal = ref(false);
const newTagName = ref('');

// Settings form
const editName = ref('');
const editDesc = ref('');
const editEmbId = ref('');
const editChatId = ref('');
const editVlmId = ref('');
const editChunkSize = ref(512);
const editChunkOverlap = ref(50);
const editMarkersText = ref('\\n\\n,\\n,。');
const editKeepSep = ref(true);
const editVecEnabled = ref(true);
const editKwEnabled = ref(true);
const editOcrEngine = ref<'rapidocr' | 'vlm' | 'disabled'>('rapidocr');
const editQGenEnabled = ref(false);
const editQGenCount = ref(3);
const savingSettings = ref(false);

let pollTimer: number | null = null;

const embeddingModels = computed(() => props.models.filter((m) => m.type === 'embedding'));
const chatModels = computed(() => props.models.filter((m) => m.type === 'chat'));
const vlmModels = computed(() => props.models.filter((m) => m.type === 'vlm'));

function syncSettingsForm(data: KnowledgeBase) {
  editName.value = data.name;
  editDesc.value = data.description;
  editEmbId.value = data.embedding_model_id;
  editChatId.value = data.chat_model_id;
  editVlmId.value = data.ocr_config.vlm_model_id || data.vlm_model_id;
  editChunkSize.value = data.chunking_config.chunk_size;
  editChunkOverlap.value = data.chunking_config.chunk_overlap;
  editMarkersText.value = data.chunking_config.split_markers.map((m) => m.replace(/\n/g, '\\n')).join(',');
  editKeepSep.value = data.chunking_config.keep_separator;
  editVecEnabled.value = data.indexing_config.vector_enabled;
  editKwEnabled.value = data.indexing_config.keyword_enabled;
  editOcrEngine.value = data.ocr_config.engine;
  editQGenEnabled.value = data.question_gen_config.enabled;
  editQGenCount.value = data.question_gen_config.question_count;
}

async function loadKb() {
  const data = await api<KnowledgeBase>(`/api/kbs/${props.kbId}`);
  kb.value = data;
  syncSettingsForm(data);
}

async function loadDocs() {
  const params = new URLSearchParams();
  if (filterTagId.value) params.set('tag_id', filterTagId.value);
  if (searchDoc.value.trim()) params.set('q', searchDoc.value.trim());
  const qs = params.toString() ? `?${params.toString()}` : '';
  documents.value = await api<DocumentItem[]>(`/api/kbs/${props.kbId}/documents${qs}`);
}

async function refreshAll() {
  await Promise.all([loadKb(), loadDocs()]);
}

function schedulePoll() {
  if (pollTimer !== null) window.clearInterval(pollTimer);
  pollTimer = window.setInterval(async () => {
    const busyDocs = documents.value.some((d) =>
      ['queued', 'parsing', 'ocr', 'chunking', 'question_gen', 'embedding'].includes(d.parse_status),
    );
    if (busyDocs) {
      await loadDocs();
      await loadKb();
    }
  }, 1500);
}

onMounted(async () => {
  await refreshAll();
  schedulePoll();
});

onUnmounted(() => {
  if (pollTimer !== null) window.clearInterval(pollTimer);
});

watch(() => props.kbId, refreshAll);

async function uploadFiles(fileList: FileList | File[]) {
  const files = Array.from(fileList);
  if (!files.length) return;
  statusMsg.value = `正在上传 ${files.length} 个文件…`;
  try {
    const fd = new FormData();
    for (const f of files) fd.append('files', f);
    if (filterTagId.value) fd.append('tag_id', filterTagId.value);
    await api(`/api/kbs/${props.kbId}/documents/upload`, { method: 'POST', body: fd });
    statusMsg.value = `已上传 ${files.length} 个文件，后台正在自动解析与索引。`;
    await refreshAll();
    emit('updated');
  } catch (e) {
    statusMsg.value = `上传失败：${(e as Error).message}`;
  }
}

function onFileChange(e: Event) {
  const input = e.target as HTMLInputElement;
  if (input.files?.length) uploadFiles(input.files);
  input.value = '';
}

function onDrop(e: DragEvent) {
  dragging.value = false;
  if (e.dataTransfer?.files?.length) uploadFiles(e.dataTransfer.files);
}

async function submitUrlImport() {
  if (!urlInput.value.trim()) return;
  await api(`/api/kbs/${props.kbId}/documents/url`, {
    method: 'POST',
    body: JSON.stringify({ url: urlInput.value.trim(), title: urlTitle.value.trim(), tag_id: filterTagId.value }),
  });
  showUrlModal.value = false;
  urlInput.value = '';
  urlTitle.value = '';
  await refreshAll();
}

async function submitManualDoc() {
  if (!manualTitle.value.trim() || !manualContent.value.trim()) return;
  await api(`/api/kbs/${props.kbId}/documents/manual`, {
    method: 'POST',
    body: JSON.stringify({ title: manualTitle.value.trim(), content: manualContent.value, tag_id: filterTagId.value }),
  });
  showManualModal.value = false;
  manualTitle.value = '';
  manualContent.value = '';
  await refreshAll();
}

async function toggleDocEnable(d: DocumentItem) {
  const next = d.enable_status === 'enabled' ? 'disabled' : 'enabled';
  await api(`/api/documents/${d.id}`, {
    method: 'PATCH',
    body: JSON.stringify({ enable_status: next }),
  });
  await loadDocs();
}

async function changeDocTag(d: DocumentItem, tagId: string) {
  await api(`/api/documents/${d.id}`, {
    method: 'PATCH',
    body: JSON.stringify({ tag_id: tagId }),
  });
  await loadDocs();
}

async function reparseDoc(d: DocumentItem) {
  await api(`/api/documents/${d.id}/reparse`, { method: 'POST' });
  await loadDocs();
}

async function deleteDoc(d: DocumentItem) {
  if (!confirm(`确定删除文档“${d.title}”及其所有分段？`)) return;
  await api(`/api/documents/${d.id}`, { method: 'DELETE' });
  await refreshAll();
  emit('updated');
}

async function createTag() {
  if (!newTagName.value.trim()) return;
  await api(`/api/kbs/${props.kbId}/tags`, {
    method: 'POST',
    body: JSON.stringify({ name: newTagName.value.trim(), color: '#b42828' }),
  });
  newTagName.value = '';
  await loadKb();
}

async function deleteTag(tagId: string) {
  await api(`/api/kbs/tags/${tagId}`, { method: 'DELETE' });
  if (filterTagId.value === tagId) filterTagId.value = '';
  await refreshAll();
}

function jumpToChunks(docId: string) {
  selectedChunkDocId.value = docId;
  activeTab.value = 'chunks';
}

async function saveKbSettings() {
  savingSettings.value = true;
  statusMsg.value = '';
  try {
    const markers = editMarkersText.value
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    await api(`/api/kbs/${props.kbId}`, {
      method: 'PATCH',
      body: JSON.stringify({
        name: editName.value,
        description: editDesc.value,
        embedding_model_id: editEmbId.value,
        chat_model_id: editChatId.value,
        vlm_model_id: editVlmId.value,
        chunking_config: {
          chunk_size: editChunkSize.value,
          chunk_overlap: editChunkOverlap.value,
          split_markers: markers.length ? markers : ['\\n\\n', '\\n', '。'],
          keep_separator: editKeepSep.value,
        },
        indexing_config: {
          vector_enabled: editVecEnabled.value,
          keyword_enabled: editKwEnabled.value,
        },
        ocr_config: {
          engine: editOcrEngine.value,
          vlm_model_id: editVlmId.value,
        },
        question_gen_config: {
          enabled: editQGenEnabled.value,
          question_count: editQGenCount.value,
        },
      }),
    });
    statusMsg.value = '知识库设置已保存。若修改了向量模型或分块规则，可点击「一键重建全库索引」。';
    await loadKb();
    emit('updated');
  } finally {
    savingSettings.value = false;
  }
}

async function reindexAll() {
  if (!confirm('确定重新解析并重建当前知识库全部文档的索引？')) return;
  const res = await api<{ queued_documents: number }>(`/api/kbs/${props.kbId}/reindex`, { method: 'POST' });
  statusMsg.value = `已将 ${res.queued_documents} 个文档加入重建索引队列。`;
  activeTab.value = 'docs';
  await loadDocs();
}

function formatSize(bytes: number): string {
  if (!bytes) return '-';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
}

function statusBadgeClass(st: string): string {
  if (st === 'completed') return 'badge-green';
  if (st === 'failed') return 'badge-red';
  return 'badge-amber';
}

function statusLabel(d: DocumentItem): string {
  const map: Record<string, string> = {
    queued: '排队中',
    parsing: '解析中',
    ocr: 'OCR识别中',
    chunking: '分段中',
    question_gen: '生成问题中',
    embedding: '向量化中',
    completed: '已完成',
    failed: '失败',
  };
  return map[d.parse_status] || d.parse_status;
}
</script>

<template>
  <div v-if="kb" style="display: flex; flex-direction: column; height: 100%; overflow: hidden;">
    <!-- Top Header & Tabs -->
    <div style="padding: 18px 32px 0; border-bottom: 1px solid var(--border); background: #fff;">
      <div style="display: flex; align-items: center; gap: 12px; margin-bottom: 14px;">
        <button class="btn btn-sm" @click="emit('back')"><ArrowLeft :size="14" /> 返回列表</button>
        <h2 style="margin: 0; font-size: 19px;">{{ kb.name }}</h2>
        <span class="badge" :class="kb.kb_type === 'faq' ? 'badge-blue' : 'badge-accent'">
          {{ kb.kb_type === 'faq' ? '问答型知识库' : '文档型知识库' }}
        </span>
        <span style="font-size: 12px; color: var(--text-muted); margin-left: auto;">
          {{ kb.kb_type === 'faq' ? `${kb.chunk_count} 条问答` : `${kb.document_count} 个文档 · ${kb.chunk_count} 个分段` }}
        </span>
      </div>

      <div style="display: flex; gap: 6px;">
        <button
          class="btn btn-sm"
          :style="activeTab === 'docs' ? 'border-bottom:2px solid var(--accent);color:var(--accent);border-radius:6px 6px 0 0;font-weight:600;' : 'border-color:transparent;background:transparent;'"
          @click="activeTab = 'docs'"
        >
          <MessageCircleQuestion v-if="kb.kb_type === 'faq'" :size="14" />
          <FileText v-else :size="14" />
          {{ kb.kb_type === 'faq' ? '问答管理 (FAQ)' : '文档管理' }}
        </button>
        <button
          v-if="kb.kb_type === 'document'"
          class="btn btn-sm"
          :style="activeTab === 'chunks' ? 'border-bottom:2px solid var(--accent);color:var(--accent);border-radius:6px 6px 0 0;font-weight:600;' : 'border-color:transparent;background:transparent;'"
          @click="activeTab = 'chunks'"
        >
          <Layers :size="14" /> 分块预览与校对
        </button>
        <button
          id="tabRetrieveTest"
          class="btn btn-sm"
          :style="activeTab === 'retrieve' ? 'border-bottom:2px solid var(--accent);color:var(--accent);border-radius:6px 6px 0 0;font-weight:600;' : 'border-color:transparent;background:transparent;'"
          @click="activeTab = 'retrieve'"
        >
          <FlaskConical :size="14" /> 检索测试
        </button>
        <button
          class="btn btn-sm"
          :style="activeTab === 'settings' ? 'border-bottom:2px solid var(--accent);color:var(--accent);border-radius:6px 6px 0 0;font-weight:600;' : 'border-color:transparent;background:transparent;'"
          @click="activeTab = 'settings'"
        >
          <Settings2 :size="14" /> 知识库设置
        </button>
      </div>
    </div>

    <!-- Body -->
    <div style="flex: 1; overflow-y: auto; padding: 22px 32px;">
      <p v-if="statusMsg" style="font-size: 13px; color: var(--accent); margin: 0 0 14px;">{{ statusMsg }}</p>

      <!-- Tab 1: FAQ -->
      <FaqPanel v-if="activeTab === 'docs' && kb.kb_type === 'faq'" :kb-id="kb.id" @changed="loadKb" />

      <!-- Tab 1: Document Management -->
      <template v-else-if="activeTab === 'docs'">
        <!-- Drop Zone -->
        <div
          style="border: 2px dashed var(--border); border-radius: 12px; padding: 20px; text-align: center; margin-bottom: 18px; transition: 0.15s;"
          :style="dragging ? 'border-color: var(--accent); background: var(--accent-soft);' : 'background: #fafafa;'"
          @dragover.prevent="dragging = true"
          @dragleave.prevent="dragging = false"
          @drop.prevent="onDrop"
        >
          <input
            ref="uploadInput"
            type="file"
            multiple
            accept=".pdf,.docx,.xlsx,.csv,.pptx,.txt,.md,.markdown,.html,.htm,.png,.jpg,.jpeg,.webp,.bmp"
            hidden
            @change="onFileChange"
          />
          <div style="font-size: 13.5px; font-weight: 600; margin-bottom: 6px;">拖拽文件到此处上传，或选择导入方式</div>
          <div style="font-size: 12px; color: var(--text-muted); margin-bottom: 12px;">
            支持 PDF（含扫描件 OCR）、DOCX、XLSX、CSV、PPTX、TXT、Markdown、HTML 及图片（PNG/JPG/WEBP）
          </div>
          <div style="display: flex; justify-content: center; gap: 10px; flex-wrap: wrap;">
            <button id="uploadFilesBtn" class="btn btn-primary btn-sm" @click="uploadInput?.click()">
              <Upload :size="14" /> 选择文件上传
            </button>
            <button class="btn btn-sm" @click="showUrlModal = true"><Globe :size="14" /> 导入网页 URL</button>
            <button class="btn btn-sm" @click="showManualModal = true"><FilePlus2 :size="14" /> 手工新建文档</button>
          </div>
        </div>

        <!-- Filter & Tag Bar -->
        <div style="display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-bottom: 14px;">
          <input
            v-model="searchDoc"
            class="input"
            style="max-width: 260px;"
            placeholder="搜索文档标题或文件名…"
            @keydown.enter="loadDocs"
          />
          <select v-model="filterTagId" class="select" style="max-width: 180px;" @change="loadDocs">
            <option value="">全部标签</option>
            <option v-for="t in kb.tags" :key="t.id" :value="t.id">{{ t.name }}</option>
          </select>
          <button class="btn btn-sm" @click="loadDocs">筛选</button>
          <button class="btn btn-sm" @click="showTagModal = true"><Tag :size="13" /> 管理标签</button>
          <button class="btn btn-sm" style="margin-left: auto;" @click="refreshAll"><RefreshCw :size="13" /> 刷新</button>
        </div>

        <!-- Document Table -->
        <div v-if="!documents.length" style="text-align: center; padding: 48px; border: 1px dashed var(--border); border-radius: 12px; color: var(--text-muted); font-size: 13px;">
          当前知识库还没有上传文档
        </div>

        <div v-else style="border: 1px solid var(--border); border-radius: 10px; overflow: hidden;">
          <table style="width: 100%; border-collapse: collapse; font-size: 13px;">
            <thead>
              <tr style="background: var(--bg-sidebar); border-bottom: 1px solid var(--border); text-align: left;">
                <th style="padding: 10px 14px;">文档名称</th>
                <th style="padding: 10px 10px;">标签</th>
                <th style="padding: 10px 10px;">大小</th>
                <th style="padding: 10px 10px;">分段</th>
                <th style="padding: 10px 10px;">解析状态</th>
                <th style="padding: 10px 10px;">启用</th>
                <th style="padding: 10px 14px; text-align: right;">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="d in documents" :key="d.id" style="border-bottom: 1px solid var(--border-soft);">
                <td style="padding: 10px 14px;">
                  <div style="font-weight: 600;">{{ d.title }}</div>
                  <div style="font-size: 11.5px; color: var(--text-muted); margin-top: 2px;">
                    {{ d.filename || d.source_url || '手工录入' }}
                    <span v-if="d.ocr_pages"> · OCR {{ d.ocr_pages }} 页</span>
                  </div>
                </td>
                <td style="padding: 10px 10px;">
                  <select
                    :value="d.tag_id"
                    class="select"
                    style="padding: 4px 6px; font-size: 12px; max-width: 120px;"
                    @change="changeDocTag(d, ($event.target as HTMLSelectElement).value)"
                  >
                    <option value="">无标签</option>
                    <option v-for="t in kb.tags" :key="t.id" :value="t.id">{{ t.name }}</option>
                  </select>
                </td>
                <td style="padding: 10px 10px; color: var(--text-secondary);">{{ formatSize(d.file_size) }}</td>
                <td style="padding: 10px 10px;">{{ d.chunk_count }}</td>
                <td style="padding: 10px 10px;">
                  <span :class="['badge', statusBadgeClass(d.parse_status)]" :title="d.error_message || d.progress_stage">
                    {{ statusLabel(d) }}
                  </span>
                  <div v-if="d.progress_stage && d.parse_status !== 'completed'" style="font-size: 11px; color: var(--text-muted); margin-top: 3px;">
                    {{ d.error_message || d.progress_stage }}
                  </div>
                </td>
                <td style="padding: 10px 10px;">
                  <label class="switch">
                    <input type="checkbox" :checked="d.enable_status === 'enabled'" @change="toggleDocEnable(d)" />
                    <span class="slider"></span>
                  </label>
                </td>
                <td style="padding: 10px 14px; text-align: right; white-space: nowrap;">
                  <button class="btn btn-sm" @click="jumpToChunks(d.id)">查看分段</button>
                  <button class="btn btn-sm" style="margin-left: 4px;" title="重新解析" @click="reparseDoc(d)">
                    <RefreshCw :size="12" />
                  </button>
                  <a
                    v-if="d.source_type === 'file'"
                    class="btn btn-sm"
                    style="margin-left: 4px; text-decoration: none;"
                    :href="`/api/documents/${d.id}/download`"
                    title="下载原件"
                  >
                    <Download :size="12" />
                  </a>
                  <button class="btn btn-sm btn-danger" style="margin-left: 4px;" @click="deleteDoc(d)">
                    <Trash2 :size="12" />
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>

      <!-- Tab 2: Chunks -->
      <ChunkPanel
        v-else-if="activeTab === 'chunks'"
        :kb-id="kb.id"
        :documents="documents"
        :initial-doc-id="selectedChunkDocId"
      />

      <!-- Tab 3: Retrieve Test -->
      <RetrieveTestPanel
        v-else-if="activeTab === 'retrieve'"
        :kb-id="kb.id"
        :models="models"
        @jump-to-chunk="jumpToChunks"
      />

      <!-- Tab 4: Settings -->
      <div v-else-if="activeTab === 'settings'" style="max-width: 700px;">
        <form style="display: grid; gap: 16px;" @submit.prevent="saveKbSettings">
          <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px;">
            <div>
              <label class="field-label">知识库名称</label>
              <input v-model="editName" class="input" required />
            </div>
            <div>
              <label class="field-label">默认 Embedding 模型</label>
              <select v-model="editEmbId" class="select">
                <option value="">跟随系统默认</option>
                <option v-for="m in embeddingModels" :key="m.id" :value="m.id">{{ m.name }}</option>
              </select>
            </div>
          </div>

          <div>
            <label class="field-label">简介说明</label>
            <textarea v-model="editDesc" rows="2" class="textarea"></textarea>
          </div>

          <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px;">
            <div>
              <label class="field-label">关联对话模型（摘要与问题生成）</label>
              <select v-model="editChatId" class="select">
                <option value="">跟随系统默认</option>
                <option v-for="m in chatModels" :key="m.id" :value="m.id">{{ m.name }}</option>
              </select>
            </div>
            <div>
              <label class="field-label">OCR 引擎模式</label>
              <select v-model="editOcrEngine" class="select">
                <option value="rapidocr">本地离线 RapidOCR（默认）</option>
                <option value="vlm">视觉大模型 VLM API</option>
                <option value="disabled">关闭 OCR</option>
              </select>
            </div>
          </div>

          <div v-if="editOcrEngine === 'vlm'">
            <label class="field-label">指定 VLM 视觉模型</label>
            <select v-model="editVlmId" class="select">
              <option value="">跟随默认 VLM 模型</option>
              <option v-for="m in vlmModels" :key="m.id" :value="m.id">{{ m.name }}</option>
            </select>
          </div>

          <div style="border: 1px solid var(--border); border-radius: 10px; padding: 14px; background: #fafafa;">
            <strong style="font-size: 13px; display: block; margin-bottom: 10px;">分段与索引规则</strong>
            <div style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px;">
              <div>
                <label class="field-label">分段长度 (chunk_size)</label>
                <input v-model.number="editChunkSize" type="number" min="100" max="4096" class="input" />
              </div>
              <div>
                <label class="field-label">重叠字数 (overlap)</label>
                <input v-model.number="editChunkOverlap" type="number" min="0" max="1024" class="input" />
              </div>
              <div>
                <label class="field-label">切分标记（逗号分隔）</label>
                <input v-model="editMarkersText" class="input" />
              </div>
            </div>
            <div style="display: flex; gap: 18px; flex-wrap: wrap; margin-top: 12px; font-size: 12.5px;">
              <label><input v-model="editKeepSep" type="checkbox" /> 保留分隔符</label>
              <label><input v-model="editVecEnabled" type="checkbox" /> 启用向量索引</label>
              <label><input v-model="editKwEnabled" type="checkbox" /> 启用全文关键词索引</label>
              <label><input v-model="editQGenEnabled" type="checkbox" /> 入库时生成检索问题（{{ editQGenCount }} 条/段）</label>
            </div>
          </div>

          <div style="display: flex; justify-content: space-between; align-items: center;">
            <button type="button" class="btn" @click="reindexAll">
              <RefreshCw :size="14" /> 一键重建全库索引
            </button>
            <button type="submit" class="btn btn-primary" :disabled="savingSettings">
              {{ savingSettings ? '保存中…' : '保存设置' }}
            </button>
          </div>
        </form>
      </div>
    </div>

    <!-- URL Modal -->
    <div v-if="showUrlModal" class="modal-overlay" @click.self="showUrlModal = false">
      <div class="modal-card narrow">
        <div class="modal-head">
          <h3>导入网页 URL</h3>
          <button class="icon-btn" @click="showUrlModal = false"><X :size="18" /></button>
        </div>
        <form class="modal-body" style="display: grid; gap: 12px;" @submit.prevent="submitUrlImport">
          <div>
            <label class="field-label">网页链接</label>
            <input v-model="urlInput" type="url" class="input" required placeholder="https://..." />
          </div>
          <div>
            <label class="field-label">自定义标题（可选）</label>
            <input v-model="urlTitle" class="input" placeholder="留空自动读取网页标题" />
          </div>
          <div class="modal-foot" style="padding: 12px 0 0; border-top: 1px solid var(--border);">
            <button type="button" class="btn" @click="showUrlModal = false">取消</button>
            <button type="submit" class="btn btn-primary">抓取并入库</button>
          </div>
        </form>
      </div>
    </div>

    <!-- Manual Doc Modal -->
    <div v-if="showManualModal" class="modal-overlay" @click.self="showManualModal = false">
      <div class="modal-card narrow">
        <div class="modal-head">
          <h3>手工新建文档</h3>
          <button class="icon-btn" @click="showManualModal = false"><X :size="18" /></button>
        </div>
        <form class="modal-body" style="display: grid; gap: 12px;" @submit.prevent="submitManualDoc">
          <div>
            <label class="field-label">文档标题</label>
            <input v-model="manualTitle" class="input" required />
          </div>
          <div>
            <label class="field-label">正文内容（支持 Markdown）</label>
            <textarea v-model="manualContent" rows="8" class="textarea" required></textarea>
          </div>
          <div class="modal-foot" style="padding: 12px 0 0; border-top: 1px solid var(--border);">
            <button type="button" class="btn" @click="showManualModal = false">取消</button>
            <button type="submit" class="btn btn-primary">保存并索引</button>
          </div>
        </form>
      </div>
    </div>

    <!-- Tag Modal -->
    <div v-if="showTagModal" class="modal-overlay" @click.self="showTagModal = false">
      <div class="modal-card narrow">
        <div class="modal-head">
          <h3>管理知识库标签</h3>
          <button class="icon-btn" @click="showTagModal = false"><X :size="18" /></button>
        </div>
        <div class="modal-body">
          <div style="display: flex; gap: 8px; margin-bottom: 14px;">
            <input v-model="newTagName" class="input" placeholder="输入新标签名…" @keydown.enter.prevent="createTag" />
            <button class="btn btn-primary" @click="createTag">添加</button>
          </div>
          <div style="display: flex; flex-wrap: wrap; gap: 8px;">
            <span v-for="t in kb.tags" :key="t.id" class="badge badge-accent" style="padding: 5px 10px; font-size: 12.5px;">
              {{ t.name }}
              <button style="border:0;background:transparent;cursor:pointer;padding:0;margin-left:4px;" @click="deleteTag(t.id)">×</button>
            </span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
