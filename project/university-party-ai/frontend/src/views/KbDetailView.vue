<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, watch } from 'vue';
import {
  ArrowLeft,
  Upload,
  FolderUp,
  FolderPlus,
  Folder,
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
  BookOpen,
  Share2,
  Images,
  Sparkles,
  AlertTriangle,
  SlidersHorizontal,
  X,
  MessageCircleQuestion,
} from 'lucide-vue-next';
import {
  api,
  type DocFolder,
  type DocumentItem,
  type KnowledgeBase,
  type ModelConfig,
  type ModelType,
} from '../api/client';
import ChunkPanel from '../components/ChunkPanel.vue';
import RetrieveTestPanel from '../components/RetrieveTestPanel.vue';
import FaqPanel from '../components/FaqPanel.vue';
import WikiPanel from '../components/WikiPanel.vue';
import GraphPanel from '../components/GraphPanel.vue';
import ImageGalleryPanel from '../components/ImageGalleryPanel.vue';
import KbInitWizardModal from '../components/KbInitWizardModal.vue';

const props = defineProps<{
  kbId: string;
  models: ModelConfig[];
}>();

const emit = defineEmits<{
  (e: 'back'): void;
  (e: 'updated'): void;
  (e: 'open-models', tab?: ModelType): void;
}>();

const kb = ref<KnowledgeBase | null>(null);
const folders = ref<DocFolder[]>([]);
const documents = ref<DocumentItem[]>([]);
const activeTab = ref<'docs' | 'wiki' | 'graph' | 'chunks' | 'images' | 'retrieve' | 'settings'>('docs');
const selectedChunkDocId = ref('');
const selectedFolderPath = ref('/');
const filterTagId = ref('');
const searchDoc = ref('');
const statusMsg = ref('');
const dragging = ref(false);
const uploadInput = ref<HTMLInputElement | null>(null);
const folderUploadInput = ref<HTMLInputElement | null>(null);
const selectedDocIds = ref<string[]>([]);
const detailDoc = ref<DocumentItem | null>(null);
const showInitWizard = ref(false);
const batchTargetFolder = ref('/');
const batchTargetTag = ref('');

// Modals
const showUrlModal = ref(false);
const urlInput = ref('');
const urlTitle = ref('');
const showManualModal = ref(false);
const manualTitle = ref('');
const manualContent = ref('');
const showTagModal = ref(false);
const newTagName = ref('');
const showFolderModal = ref(false);
const newFolderName = ref('');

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
const editWikiEnabled = ref(true);
const editGraphEnabled = ref(false);
const editOcrEngine = ref<'rapidocr' | 'vlm' | 'disabled'>('rapidocr');
const editQGenEnabled = ref(false);
const editQGenCount = ref(3);
const editAutoTagEnabled = ref(false);
const editProfileEnabled = ref(true);
const editExtractEnabled = ref(false);
const editExtractTags = ref('包含,属于,适用于,前置步骤,依据');
const editExtractText = ref('');
const savingSettings = ref(false);
const generatingProfile = ref(false);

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
  editWikiEnabled.value = data.indexing_config.wiki_enabled ?? true;
  editGraphEnabled.value = data.indexing_config.graph_enabled ?? false;
  editOcrEngine.value = data.ocr_config.engine;
  editQGenEnabled.value = data.question_gen_config.enabled;
  editQGenCount.value = data.question_gen_config.question_count;
  editAutoTagEnabled.value = data.auto_tag_config?.enabled ?? false;
  editProfileEnabled.value = data.profile_config?.enabled ?? true;
  editExtractEnabled.value = data.extract_config?.enabled ?? false;
  editExtractTags.value = (data.extract_config?.tags || ['包含', '属于', '适用于', '前置步骤', '依据']).join(',');
  editExtractText.value = data.extract_config?.text || '';
}

async function loadKb() {
  const data = await api<KnowledgeBase>(`/api/kbs/${props.kbId}`);
  kb.value = data;
  syncSettingsForm(data);
}

async function loadFolders() {
  folders.value = await api<DocFolder[]>(`/api/kbs/${props.kbId}/folders`);
}

async function loadDocs() {
  const params = new URLSearchParams();
  if (filterTagId.value) params.set('tag_id', filterTagId.value);
  if (selectedFolderPath.value && selectedFolderPath.value !== '/') params.set('folder_path', selectedFolderPath.value);
  if (searchDoc.value.trim()) params.set('q', searchDoc.value.trim());
  const qs = params.toString() ? `?${params.toString()}` : '';
  documents.value = await api<DocumentItem[]>(`/api/kbs/${props.kbId}/documents${qs}`);
}

async function refreshAll() {
  await Promise.all([loadKb(), loadFolders(), loadDocs()]);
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

watch(() => props.kbId, () => {
  selectedFolderPath.value = '/';
  refreshAll();
});

async function uploadFiles(fileList: FileList | File[], withRelativePaths = false) {
  const files = Array.from(fileList);
  if (!files.length) return;
  statusMsg.value = `正在上传 ${files.length} 个文件…`;
  try {
    const fd = new FormData();
    const rels: string[] = [];
    for (const f of files) {
      fd.append('files', f);
      rels.push((f as File & { webkitRelativePath?: string }).webkitRelativePath || '');
    }
    if (filterTagId.value) fd.append('tag_id', filterTagId.value);
    fd.append('folder_path', selectedFolderPath.value || '/');
    if (withRelativePaths) fd.append('relative_paths', JSON.stringify(rels));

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
  if (input.files?.length) uploadFiles(input.files, false);
  input.value = '';
}

function onFolderChange(e: Event) {
  const input = e.target as HTMLInputElement;
  if (input.files?.length) uploadFiles(input.files, true);
  input.value = '';
}

function onDrop(e: DragEvent) {
  dragging.value = false;
  if (e.dataTransfer?.files?.length) uploadFiles(e.dataTransfer.files, false);
}

async function submitUrlImport() {
  if (!urlInput.value.trim()) return;
  await api(`/api/kbs/${props.kbId}/documents/url`, {
    method: 'POST',
    body: JSON.stringify({
      url: urlInput.value.trim(),
      title: urlTitle.value.trim(),
      tag_id: filterTagId.value,
      folder_path: selectedFolderPath.value || '/',
    }),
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
    body: JSON.stringify({
      title: manualTitle.value.trim(),
      content: manualContent.value,
      tag_id: filterTagId.value,
      folder_path: selectedFolderPath.value || '/',
    }),
  });
  showManualModal.value = false;
  manualTitle.value = '';
  manualContent.value = '';
  await refreshAll();
}

async function createDocFolder() {
  if (!newFolderName.value.trim()) return;
  await api(`/api/kbs/${props.kbId}/folders`, {
    method: 'POST',
    body: JSON.stringify({ name: newFolderName.value.trim(), parent_path: selectedFolderPath.value || '/' }),
  });
  newFolderName.value = '';
  showFolderModal.value = false;
  await loadFolders();
}

async function deleteDocFolder(f: DocFolder) {
  if (!confirm(`确定删除文件夹“${f.name}”？（文档将移回上级目录）`)) return;
  await api(`/api/kbs/folders/${f.id}`, { method: 'DELETE' });
  if (selectedFolderPath.value.startsWith(f.path)) selectedFolderPath.value = '/';
  await refreshAll();
}

async function moveDocFolder(d: DocumentItem, folderPath: string) {
  await api(`/api/documents/${d.id}`, {
    method: 'PATCH',
    body: JSON.stringify({ folder_path: folderPath }),
  });
  await loadDocs();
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
  detailDoc.value = null;
  activeTab.value = 'chunks';
}

function toggleSelectAllDocs(checked: boolean) {
  selectedDocIds.value = checked ? documents.value.map((d) => d.id) : [];
}

function toggleDocSelection(docId: string) {
  if (selectedDocIds.value.includes(docId)) {
    selectedDocIds.value = selectedDocIds.value.filter((x) => x !== docId);
  } else {
    selectedDocIds.value = [...selectedDocIds.value, docId];
  }
}

async function runBatchAction(action: 'enable' | 'disable' | 'move' | 'tag' | 'delete') {
  if (!selectedDocIds.value.length) return;
  if (action === 'delete' && !confirm(`确定批量删除选中的 ${selectedDocIds.value.length} 篇文档？`)) return;
  const res = await api<{ affected: number }>(`/api/kbs/${props.kbId}/documents/batch`, {
    method: 'POST',
    body: JSON.stringify({
      doc_ids: selectedDocIds.value,
      action,
      folder_path: batchTargetFolder.value,
      tag_id: batchTargetTag.value,
    }),
  });
  statusMsg.value = `批量操作完成，共影响 ${res.affected} 篇文档。`;
  selectedDocIds.value = [];
  await refreshAll();
  emit('updated');
}

async function batchExtractGraph() {
  if (!selectedDocIds.value.length) return;
  statusMsg.value = `正在从选中的 ${selectedDocIds.value.length} 篇文档抽取知识图谱…`;
  try {
    const res = await api<{ processed_docs: number; new_entities: number; new_relations: number }>(
      `/api/kbs/${props.kbId}/graph/extract`,
      { method: 'POST', body: JSON.stringify({ doc_ids: selectedDocIds.value }) },
    );
    statusMsg.value = `抽取完成：处理 ${res.processed_docs} 篇，新增 ${res.new_entities} 实体、${res.new_relations} 关系。`;
    await loadKb();
  } catch (e) {
    statusMsg.value = `抽取失败：${(e as Error).message}`;
  }
}

async function saveKbSettings() {
  savingSettings.value = true;
  statusMsg.value = '';
  try {
    const markers = editMarkersText.value
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    const relTags = editExtractTags.value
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
          wiki_enabled: editWikiEnabled.value,
          graph_enabled: editGraphEnabled.value,
        },
        ocr_config: {
          engine: editOcrEngine.value,
          vlm_model_id: editVlmId.value,
        },
        question_gen_config: {
          enabled: editQGenEnabled.value,
          question_count: editQGenCount.value,
        },
        auto_tag_config: { enabled: editAutoTagEnabled.value },
        profile_config: { enabled: editProfileEnabled.value },
        extract_config: {
          enabled: editExtractEnabled.value,
          tags: relTags.length ? relTags : ['包含', '属于', '适用于', '前置步骤', '依据'],
          text: editExtractText.value,
          nodes: kb.value?.extract_config?.nodes || [],
          relations: kb.value?.extract_config?.relations || [],
        },
      }),
    });
    statusMsg.value = '知识库设置已保存。若修改了向量模型、分块规则或开启了图谱抽取，可点击「一键重建全库索引」。';
    await loadKb();
    emit('updated');
  } finally {
    savingSettings.value = false;
  }
}

async function generateProfile() {
  generatingProfile.value = true;
  try {
    await api(`/api/kbs/${props.kbId}/profile/generate`, { method: 'POST' });
    await loadKb();
  } finally {
    generatingProfile.value = false;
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
    <div style="padding: 16px 28px 0; border-bottom: 1px solid var(--border); background: #fff;">
      <div style="display: flex; align-items: center; gap: 10px; margin-bottom: 12px; flex-wrap: wrap;">
        <button class="btn btn-sm" @click="emit('back')"><ArrowLeft :size="14" /> 返回列表</button>
        <h2 style="margin: 0; font-size: 19px;">{{ kb.name }}</h2>
        <span class="badge" :class="kb.kb_type === 'faq' ? 'badge-blue' : 'badge-accent'">
          {{ kb.kb_type === 'faq' ? '问答型知识库' : '文档型知识库' }}
        </span>
        <span style="font-size: 12px; color: var(--text-muted); margin-left: auto;">
          {{ kb.document_count }} 文档 · {{ kb.chunk_count }} 分段 · {{ kb.wiki_page_count }} Wiki · {{ kb.graph_entity_count }} 实体 · {{ kb.image_count }} 图片
        </span>
        <button class="btn btn-sm" @click="showInitWizard = true">
          <SlidersHorizontal :size="13" /> 初始化向导
        </button>
      </div>

      <div style="display: flex; gap: 4px; flex-wrap: wrap;">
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
          id="tabWiki"
          class="btn btn-sm"
          :style="activeTab === 'wiki' ? 'border-bottom:2px solid var(--accent);color:var(--accent);border-radius:6px 6px 0 0;font-weight:600;' : 'border-color:transparent;background:transparent;'"
          @click="activeTab = 'wiki'"
        >
          <BookOpen :size="14" /> Wiki 维基 ({{ kb.wiki_page_count }})
        </button>
        <button
          id="tabGraph"
          v-if="kb.kb_type === 'document'"
          class="btn btn-sm"
          :style="activeTab === 'graph' ? 'border-bottom:2px solid var(--accent);color:var(--accent);border-radius:6px 6px 0 0;font-weight:600;' : 'border-color:transparent;background:transparent;'"
          @click="activeTab = 'graph'"
        >
          <Share2 :size="14" /> 知识图谱 ({{ kb.graph_entity_count }})
        </button>
        <button
          v-if="kb.kb_type === 'document'"
          class="btn btn-sm"
          :style="activeTab === 'chunks' ? 'border-bottom:2px solid var(--accent);color:var(--accent);border-radius:6px 6px 0 0;font-weight:600;' : 'border-color:transparent;background:transparent;'"
          @click="activeTab = 'chunks'"
        >
          <Layers :size="14" /> 分块校对
        </button>
        <button
          v-if="kb.kb_type === 'document'"
          class="btn btn-sm"
          :style="activeTab === 'images' ? 'border-bottom:2px solid var(--accent);color:var(--accent);border-radius:6px 6px 0 0;font-weight:600;' : 'border-color:transparent;background:transparent;'"
          @click="activeTab = 'images'"
        >
          <Images :size="14" /> 图片画廊 ({{ kb.image_count }})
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
    <div style="flex: 1; overflow-y: auto; padding: 20px 28px;">
      <!-- Pre-KB Readiness / Dimension Mismatch Warning -->
      <div
        v-if="!kb.readiness?.ready || kb.readiness?.dimension_mismatch"
        style="padding: 11px 14px; border-radius: 10px; background: #fffbeb; border: 1px solid #fde68a; color: #92400e; display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 14px; font-size: 12.5px;"
      >
        <AlertTriangle :size="16" />
        <span v-if="!kb.readiness?.ready">
          使用前配置未就绪：<strong>{{ kb.readiness?.missing?.join('；') }}</strong>
        </span>
        <span v-else-if="kb.readiness?.dimension_mismatch">
          当前绑定的 Embedding 向量维度（{{ kb.embedding_dimension }} 维）与历史分段向量维度不一致，请重建全库索引以确保检索准确。
        </span>
        <div style="margin-left: auto; display: flex; gap: 8px;">
          <button v-if="!kb.readiness?.ready" class="btn btn-primary btn-sm" @click="emit('open-models', 'embedding')">配置模型</button>
          <button class="btn btn-sm" @click="showInitWizard = true">重新初始化配置</button>
          <button v-if="kb.readiness?.dimension_mismatch" class="btn btn-primary btn-sm" @click="reindexAll">一键重建索引</button>
        </div>
      </div>

      <p v-if="statusMsg" style="font-size: 13px; color: var(--accent); margin: 0 0 14px;">{{ statusMsg }}</p>

      <!-- Tab 1: FAQ -->
      <FaqPanel v-if="activeTab === 'docs' && kb.kb_type === 'faq'" :kb-id="kb.id" @changed="loadKb" />

      <!-- Tab 1: Document Management with Folder Tree -->
      <div v-else-if="activeTab === 'docs'" style="display: grid; grid-template-columns: 210px 1fr; gap: 18px; align-items: start;">
        <!-- Folder Sidebar -->
        <div style="border: 1px solid var(--border); border-radius: 12px; padding: 12px; background: #fafafa;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px;">
            <strong style="font-size: 12.5px;">文件夹目录</strong>
            <button class="mini-icon-btn" title="新建文件夹" @click="showFolderModal = true"><FolderPlus :size="15" /></button>
          </div>
          <button
            class="nav-item"
            :class="{ active: selectedFolderPath === '/' }"
            style="padding: 7px 8px; font-size: 13px;"
            @click="selectedFolderPath = '/'; loadDocs()"
          >
            <Folder :size="14" /> 全部文档 (/)
          </button>
          <div v-for="f in folders" :key="f.id" style="display: flex; align-items: center; gap: 4px;">
            <button
              class="nav-item"
              :class="{ active: selectedFolderPath === f.path }"
              style="padding: 6px 8px; font-size: 12.5px; flex: 1;"
              :title="f.path"
              @click="selectedFolderPath = f.path; loadDocs()"
            >
              <Folder :size="13" />
              <span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">{{ f.path }}</span>
            </button>
            <button class="mini-icon-btn" @click="deleteDocFolder(f)"><Trash2 :size="12" /></button>
          </div>
        </div>

        <!-- Docs Main Area -->
        <div>
          <!-- Drop Zone -->
          <div
            style="border: 2px dashed var(--border); border-radius: 12px; padding: 18px; text-align: center; margin-bottom: 16px; transition: 0.15s;"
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
            <input ref="folderUploadInput" type="file" webkitdirectory directory multiple hidden @change="onFolderChange" />
            <div style="font-size: 13.5px; font-weight: 600; margin-bottom: 5px;">
              当前目录：<code>{{ selectedFolderPath }}</code> · 拖拽文件上传或选择导入方式
            </div>
            <div style="font-size: 12px; color: var(--text-muted); margin-bottom: 12px;">
              支持 PDF（含扫描件 OCR 与插图提取）、DOCX、XLSX、CSV、PPTX、TXT、Markdown、HTML 及图片
            </div>
            <div style="display: flex; justify-content: center; gap: 8px; flex-wrap: wrap;">
              <button id="uploadFilesBtn" class="btn btn-primary btn-sm" @click="uploadInput?.click()">
                <Upload :size="14" /> 选择文件上传
              </button>
              <button class="btn btn-sm" @click="folderUploadInput?.click()">
                <FolderUp :size="14" /> 上传整个文件夹
              </button>
              <button class="btn btn-sm" @click="showUrlModal = true"><Globe :size="14" /> 导入网页 URL</button>
              <button class="btn btn-sm" @click="showManualModal = true"><FilePlus2 :size="14" /> 手工新建文档</button>
            </div>
          </div>

          <!-- Filter & Tag Bar -->
          <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 12px;">
            <input
              v-model="searchDoc"
              class="input"
              style="max-width: 240px;"
              placeholder="搜索文档标题或文件名…"
              @keydown.enter="loadDocs"
            />
            <select v-model="filterTagId" class="select" style="max-width: 160px;" @change="loadDocs">
              <option value="">全部标签</option>
              <option v-for="t in kb.tags" :key="t.id" :value="t.id">{{ t.name }}</option>
            </select>
            <button class="btn btn-sm" @click="loadDocs">筛选</button>
            <button class="btn btn-sm" @click="showTagModal = true"><Tag :size="13" /> 管理标签</button>
            <button class="btn btn-sm" style="margin-left: auto;" @click="refreshAll"><RefreshCw :size="13" /> 刷新</button>
          </div>

          <!-- Batch Actions Bar -->
          <div
            v-if="selectedDocIds.length"
            style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 8px 12px; border-radius: 8px; background: var(--accent-soft); border: 1px solid var(--accent-border); margin-bottom: 12px; font-size: 12.5px;"
          >
            <strong>已选 {{ selectedDocIds.length }} 篇</strong>
            <button class="btn btn-sm" @click="runBatchAction('enable')">批量启用</button>
            <button class="btn btn-sm" @click="runBatchAction('disable')">批量禁用</button>
            <select v-model="batchTargetFolder" class="select" style="width: 120px; padding: 4px 6px;">
              <option value="/">目录 /</option>
              <option v-for="f in folders" :key="f.id" :value="f.path">{{ f.path }}</option>
            </select>
            <button class="btn btn-sm" @click="runBatchAction('move')">移动到目录</button>
            <select v-model="batchTargetTag" class="select" style="width: 110px; padding: 4px 6px;">
              <option value="">清除标签</option>
              <option v-for="t in kb.tags" :key="t.id" :value="t.id">{{ t.name }}</option>
            </select>
            <button class="btn btn-sm" @click="runBatchAction('tag')">批量打标</button>
            <button class="btn btn-sm" @click="batchExtractGraph">批量抽图谱</button>
            <button class="btn btn-sm btn-danger" style="margin-left: auto;" @click="runBatchAction('delete')">批量删除</button>
          </div>

          <div v-if="!documents.length" style="text-align: center; padding: 48px; border: 1px dashed var(--border); border-radius: 12px; color: var(--text-muted); font-size: 13px;">
            当前目录下暂无文档
          </div>

          <div v-else style="border: 1px solid var(--border); border-radius: 10px; overflow: hidden;">
            <table style="width: 100%; border-collapse: collapse; font-size: 13px;">
              <thead>
                <tr style="background: var(--bg-sidebar); border-bottom: 1px solid var(--border); text-align: left;">
                  <th style="padding: 10px 8px 10px 12px; width: 32px;">
                    <input
                      type="checkbox"
                      :checked="documents.length > 0 && selectedDocIds.length === documents.length"
                      @change="toggleSelectAllDocs(($event.target as HTMLInputElement).checked)"
                    />
                  </th>
                  <th style="padding: 10px 10px;">文档名称与画像</th>
                  <th style="padding: 10px 8px;">目录</th>
                  <th style="padding: 10px 8px;">标签</th>
                  <th style="padding: 10px 8px;">分段 / 大小</th>
                  <th style="padding: 10px 8px;">状态</th>
                  <th style="padding: 10px 8px;">启用</th>
                  <th style="padding: 10px 12px; text-align: right;">操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="d in documents" :key="d.id" style="border-bottom: 1px solid var(--border-soft);">
                  <td style="padding: 10px 8px 10px 12px;">
                    <input
                      type="checkbox"
                      :checked="selectedDocIds.includes(d.id)"
                      @change="toggleDocSelection(d.id)"
                    />
                  </td>
                  <td style="padding: 10px 10px; max-width: 270px;">
                    <button
                      type="button"
                      style="border:0;background:transparent;padding:0;text-align:left;font-weight:600;color:var(--text-main);cursor:pointer;"
                      @click="detailDoc = d"
                    >
                      {{ d.title }}
                    </button>
                    <div style="font-size: 11.5px; color: var(--text-muted); margin-top: 2px;">
                      {{ d.filename || d.source_url || '手工录入' }}
                      <span v-if="d.ocr_pages"> · OCR {{ d.ocr_pages }} 页</span>
                    </div>
                    <div v-if="d.profile?.topic" style="font-size: 11px; color: var(--accent); margin-top: 3px;">
                      画像：{{ d.profile.doc_type ? `[${d.profile.doc_type}] ` : '' }}{{ d.profile.topic }}
                    </div>
                  </td>
                  <td style="padding: 10px 8px;">
                    <select
                      :value="d.folder_path || '/'"
                      class="select"
                      style="padding: 4px 6px; font-size: 12px; max-width: 120px;"
                      @change="moveDocFolder(d, ($event.target as HTMLSelectElement).value)"
                    >
                      <option value="/">/</option>
                      <option v-for="f in folders" :key="f.id" :value="f.path">{{ f.path }}</option>
                    </select>
                  </td>
                  <td style="padding: 10px 8px;">
                    <select
                      :value="d.tag_id"
                      class="select"
                      style="padding: 4px 6px; font-size: 12px; max-width: 110px;"
                      @change="changeDocTag(d, ($event.target as HTMLSelectElement).value)"
                    >
                      <option value="">无标签</option>
                      <option v-for="t in kb.tags" :key="t.id" :value="t.id">{{ t.name }}</option>
                    </select>
                  </td>
                  <td style="padding: 10px 8px; color: var(--text-secondary);">
                    {{ d.chunk_count }} 段 · {{ formatSize(d.file_size) }}
                  </td>
                  <td style="padding: 10px 8px;">
                    <span :class="['badge', statusBadgeClass(d.parse_status)]" :title="d.error_message || d.progress_stage">
                      {{ statusLabel(d) }}
                    </span>
                    <div v-if="d.progress_stage && d.parse_status !== 'completed'" style="font-size: 11px; color: var(--text-muted); margin-top: 2px;">
                      {{ d.error_message || d.progress_stage }}
                    </div>
                  </td>
                  <td style="padding: 10px 8px;">
                    <label class="switch">
                      <input type="checkbox" :checked="d.enable_status === 'enabled'" @change="toggleDocEnable(d)" />
                      <span class="slider"></span>
                    </label>
                  </td>
                  <td style="padding: 10px 12px; text-align: right; white-space: nowrap;">
                    <button class="btn btn-sm" @click="jumpToChunks(d.id)">分段</button>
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
        </div>
      </div>

      <!-- Tab 2: Wiki -->
      <WikiPanel v-else-if="activeTab === 'wiki'" :kb-id="kb.id" :documents="documents" @changed="loadKb" />

      <!-- Tab 3: Knowledge Graph -->
      <GraphPanel v-else-if="activeTab === 'graph'" :kb-id="kb.id" @changed="loadKb" />

      <!-- Tab 4: Chunks -->
      <ChunkPanel v-else-if="activeTab === 'chunks'" :kb-id="kb.id" :documents="documents" :initial-doc-id="selectedChunkDocId" />

      <!-- Tab 5: Image Gallery -->
      <ImageGalleryPanel v-else-if="activeTab === 'images'" :kb-id="kb.id" :documents="documents" />

      <!-- Tab 6: Retrieve Test -->
      <RetrieveTestPanel v-else-if="activeTab === 'retrieve'" :kb-id="kb.id" :models="models" @jump-to-chunk="jumpToChunks" />

      <!-- Tab 7: Settings & AI Profile -->
      <div v-else-if="activeTab === 'settings'" style="max-width: 760px; display: grid; gap: 18px;">
        <!-- AI KB Profile Card -->
        <div style="border: 1px solid var(--border); border-radius: 12px; padding: 16px; background: #fafafa;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
            <strong style="font-size: 14px;">AI 知识库智能画像</strong>
            <button class="btn btn-sm" :disabled="generatingProfile" @click="generateProfile">
              <Sparkles :size="13" /> {{ generatingProfile ? '生成中…' : '生成 / 刷新画像' }}
            </button>
          </div>
          <p style="margin: 0; font-size: 13px; color: var(--text-secondary); line-height: 1.65;">
            {{ kb.generated_profile || '尚未生成知识库画像，上传资料或建立 Wiki 后可点击右上角一键提炼知识库概览。' }}
          </p>
        </div>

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
              <label class="field-label">关联对话模型（摘要 / 问题生成 / Wiki / 图谱）</label>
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
            <strong style="font-size: 13px; display: block; margin-bottom: 10px;">分段与四路索引策略</strong>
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
            <div style="display: flex; gap: 16px; flex-wrap: wrap; margin-top: 12px; font-size: 12.5px;">
              <label><input v-model="editKeepSep" type="checkbox" /> 保留分隔符</label>
              <label><input v-model="editVecEnabled" type="checkbox" /> 向量索引</label>
              <label><input v-model="editKwEnabled" type="checkbox" /> 全文关键词索引</label>
              <label><input v-model="editWikiEnabled" type="checkbox" /> 启用 Wiki 维基检索</label>
              <label><input v-model="editGraphEnabled" type="checkbox" /> 启用 GraphRAG 图谱</label>
              <label><input v-model="editQGenEnabled" type="checkbox" /> 问题生成增强（{{ editQGenCount }} 条/段）</label>
              <label><input v-model="editProfileEnabled" type="checkbox" /> 自动生成文档画像</label>
              <label><input v-model="editAutoTagEnabled" type="checkbox" /> 入库自动匹配标签</label>
            </div>
          </div>

          <div style="border: 1px solid var(--border); border-radius: 10px; padding: 14px; background: #fafafa;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px;">
              <strong style="font-size: 13px;">知识图谱自动抽取配置 (extract_config)</strong>
              <label style="font-size: 12.5px;"><input v-model="editExtractEnabled" type="checkbox" /> 入库时自动抽取图谱</label>
            </div>
            <div style="display: grid; gap: 10px;">
              <div>
                <label class="field-label">引导关系类型标签（逗号分隔）</label>
                <input v-model="editExtractTags" class="input" placeholder="包含,属于,适用于,前置步骤,依据" />
              </div>
              <div>
                <label class="field-label">Few-Shot 引导示例文本（可选）</label>
                <textarea v-model="editExtractText" rows="2" class="textarea" placeholder="粘贴一段典型党建规定示例文本引导抽取风格…"></textarea>
              </div>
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

    <!-- New Folder Modal -->
    <div v-if="showFolderModal" class="modal-overlay" @click.self="showFolderModal = false">
      <div class="modal-card narrow">
        <div class="modal-head">
          <h3>新建文件夹（父目录：{{ selectedFolderPath }}）</h3>
          <button class="icon-btn" @click="showFolderModal = false"><X :size="18" /></button>
        </div>
        <form class="modal-body" style="display: grid; gap: 12px;" @submit.prevent="createDocFolder">
          <input v-model.trim="newFolderName" class="input" required placeholder="例如：2026学年通知" />
          <div class="modal-foot" style="padding: 12px 0 0; border-top: 1px solid var(--border);">
            <button type="button" class="btn" @click="showFolderModal = false">取消</button>
            <button type="submit" class="btn btn-primary">创建</button>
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
    <!-- Document Detail Modal (Summary & AI Profile) -->
    <div v-if="detailDoc" class="modal-overlay" @click.self="detailDoc = null">
      <div class="modal-card narrow">
        <div class="modal-head">
          <h3>文档详情 · {{ detailDoc.title }}</h3>
          <button class="icon-btn" @click="detailDoc = null"><X :size="18" /></button>
        </div>
        <div class="modal-body" style="display: grid; gap: 12px; font-size: 13px;">
          <div style="display: flex; gap: 6px; flex-wrap: wrap;">
            <span class="badge">目录 {{ detailDoc.folder_path || '/' }}</span>
            <span class="badge">{{ detailDoc.chunk_count }} 个分段</span>
            <span v-if="detailDoc.ocr_pages" class="badge badge-amber">OCR {{ detailDoc.ocr_pages }} 页</span>
            <span v-if="detailDoc.profile?.doc_type" class="badge badge-accent">{{ detailDoc.profile.doc_type }}</span>
          </div>
          <div>
            <strong>AI 文档摘要：</strong>
            <p style="margin: 6px 0 0; color: var(--text-secondary); line-height: 1.6;">
              {{ detailDoc.summary || '暂无摘要' }}
            </p>
          </div>
          <div v-if="detailDoc.profile?.topic || detailDoc.profile?.scope" style="border: 1px solid var(--border); border-radius: 8px; padding: 10px; background: #fafafa;">
            <div v-if="detailDoc.profile?.topic"><strong>核心主题：</strong>{{ detailDoc.profile.topic }}</div>
            <div v-if="detailDoc.profile?.scope" style="margin-top: 4px;"><strong>适用范围：</strong>{{ detailDoc.profile.scope }}</div>
            <div v-if="detailDoc.profile?.sample_questions?.length" style="margin-top: 6px;">
              <strong>推荐提问：</strong>
              <ul style="margin: 4px 0 0; padding-left: 18px;">
                <li v-for="(sq, i) in detailDoc.profile.sample_questions" :key="i">{{ sq }}</li>
              </ul>
            </div>
          </div>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="jumpToChunks(detailDoc.id)">查看全部分段</button>
          <button class="btn btn-primary" @click="detailDoc = null">关闭</button>
        </div>
      </div>
    </div>

    <!-- Re-run Initialization Wizard Modal -->
    <KbInitWizardModal
      v-if="showInitWizard && kb"
      :models="models"
      :initial-kb="kb"
      @close="showInitWizard = false"
      @saved="showInitWizard = false; loadKb(); emit('updated')"
      @open-models="(tab) => emit('open-models', tab)"
    />
  </div>
</template>
