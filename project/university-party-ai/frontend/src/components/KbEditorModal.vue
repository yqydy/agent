<script setup lang="ts">
import { ref, computed } from 'vue';
import {
  Info,
  Cpu,
  Database,
  FileSearch,
  Scissors,
  Image as ImageIcon,
  Volume2,
  Share2,
  SlidersHorizontal,
  HardDrive,
  X,
  Check,
  Play,
  RefreshCw,
  Sparkles,
  Plus,
} from 'lucide-vue-next';
import {
  api,
  type ChunkPreviewItem,
  type KbType,
  type KnowledgeBase,
  type ModelConfig,
  type ModelType,
} from '../api/client';

const props = defineProps<{
  models: ModelConfig[];
  initialKb?: KnowledgeBase | null;
}>();

const emit = defineEmits<{
  (e: 'close'): void;
  (e: 'saved', kb: KnowledgeBase): void;
  (e: 'open-models', tab?: ModelType): void;
  (e: 'reindexed'): void;
}>();

type SectionKey =
  | 'basic'
  | 'models'
  | 'vector_store'
  | 'parser'
  | 'chunking'
  | 'image'
  | 'audio'
  | 'graph'
  | 'advanced'
  | 'storage';

const activeSection = ref<SectionKey>('basic');
const isEdit = computed(() => Boolean(props.initialKb));

const navGroups: { title: string; items: { key: SectionKey; label: string }[] }[] = [
  {
    title: '基础',
    items: [
      { key: 'basic', label: '基本信息' },
      { key: 'models', label: '模型配置' },
      { key: 'vector_store', label: '向量存储' },
    ],
  },
  {
    title: '索引与解析',
    items: [
      { key: 'parser', label: '解析引擎' },
      { key: 'chunking', label: '分块设置' },
      { key: 'image', label: '图像处理' },
      { key: 'audio', label: '音频处理' },
      { key: 'graph', label: '知识图谱' },
      { key: 'advanced', label: '高级设置' },
    ],
  },
  {
    title: '存储与数据',
    items: [{ key: 'storage', label: '存储引擎' }],
  },
];

// Form fields
const kbType = ref<KbType>(props.initialKb?.kb_type || 'document');
const ragEnabled = ref(
  props.initialKb
    ? Boolean(props.initialKb.indexing_config?.vector_enabled || props.initialKb.indexing_config?.keyword_enabled)
    : true,
);
const wikiEnabled = ref(props.initialKb ? Boolean(props.initialKb.indexing_config?.wiki_enabled) : false);
const name = ref(props.initialKb?.name || '');
const description = ref(props.initialKb?.description || '');

const embModels = computed(() => props.models.filter((m) => m.type === 'embedding'));
const chatModels = computed(() => props.models.filter((m) => m.type === 'chat'));
const vlmModels = computed(() => props.models.filter((m) => m.type === 'vlm'));

const embeddingModelId = ref(
  props.initialKb?.embedding_model_id || embModels.value.find((m) => m.is_default)?.id || embModels.value[0]?.id || '',
);
const chatModelId = ref(
  props.initialKb?.chat_model_id || chatModels.value.find((m) => m.is_default)?.id || chatModels.value[0]?.id || '',
);

const vectorEnabled = ref(props.initialKb?.indexing_config?.vector_enabled ?? true);
const keywordEnabled = ref(props.initialKb?.indexing_config?.keyword_enabled ?? true);

const parentChild = ref(props.initialKb?.chunking_config?.enable_parent_child ?? true);
const childSize = ref(props.initialKb?.chunking_config?.child_chunk_size ?? 200);
const chunkSize = ref(props.initialKb?.chunking_config?.chunk_size || 512);
const chunkOverlap = ref(props.initialKb?.chunking_config?.chunk_overlap ?? 50);
const markersText = ref(
  props.initialKb?.chunking_config?.split_markers?.map((m) => m.replace(/\n/g, '\\n')).join(',') || '\\n\\n,\\n,。',
);
const keepSeparator = ref(props.initialKb?.chunking_config?.keep_separator ?? true);
const sampleText = ref(
  '# 第一章 发展党员工作原则\n发展党员工作应当把政治标准放在首位，坚持慎重发展、均衡发展，有领导、有计划地进行。\n\n# 第二章 入党积极分子培养\n入党申请人递交入党申请书后，党支部应当在一个月内派人同入党申请人谈话。',
);
const previewChunks = ref<ChunkPreviewItem[]>([]);
const previewing = ref(false);

const ocrEngine = ref<'rapidocr' | 'vlm' | 'disabled'>(props.initialKb?.ocr_config?.engine || 'rapidocr');
const vlmModelId = ref(props.initialKb?.ocr_config?.vlm_model_id || vlmModels.value.find((m) => m.is_default)?.id || '');

const graphEnabled = ref(props.initialKb?.indexing_config?.graph_enabled ?? false);
const extractEnabled = ref(props.initialKb?.extract_config?.enabled ?? false);
const extractTagsText = ref(
  (props.initialKb?.extract_config?.tags || ['包含', '属于', '适用于', '前置步骤', '依据']).join(','),
);
const extractSampleText = ref(props.initialKb?.extract_config?.text || '');

const qgenEnabled = ref(props.initialKb?.question_gen_config?.enabled ?? false);
const qgenCount = ref(props.initialKb?.question_gen_config?.question_count || 3);
const profileEnabled = ref(props.initialKb?.profile_config?.enabled ?? true);
const autoTagEnabled = ref(props.initialKb?.auto_tag_config?.enabled ?? false);
const generatedProfile = ref(props.initialKb?.generated_profile || '');
const generatingProfile = ref(false);

const presetTags = ref<string[]>(['党章党规', '发展党员', '组织生活']);
const presetWikiFolders = ref<string[]>(['制度总则', '办事流程']);

const submitting = ref(false);
const reindexing = ref(false);
const errorMsg = ref('');
const statusMsg = ref('');

const sectionHeaderMap: Record<SectionKey, { title: string; subtitle: string }> = {
  basic: { title: '基本信息', subtitle: '设置知识库的名称和描述信息' },
  models: { title: '模型配置', subtitle: '绑定当前知识库使用的向量模型与对话模型' },
  vector_store: { title: '向量存储', subtitle: '本机嵌入式 SQLite + FTS5 + 向量混合检索引擎' },
  parser: { title: '解析引擎', subtitle: '支持 PDF、Word、Excel、PPT、HTML、Markdown 及网页 URL 解析' },
  chunking: { title: '分块设置', subtitle: '配置文档切分长度、重叠与实时试切预览' },
  image: { title: '图像处理', subtitle: '配置扫描件 PDF 与图片内容的 OCR 识别方式' },
  audio: { title: '音频处理', subtitle: '本机文本与文档知识库默认配置' },
  graph: { title: '知识图谱', subtitle: '配置实体与关系自动抽取规则及 GraphRAG 增强' },
  advanced: { title: '高级设置', subtitle: '配置问题生成增强、自动打标与 AI 知识库画像' },
  storage: { title: '存储引擎', subtitle: '管理本机原文件存储与全库索引重建' },
};

function selectStrategy(target: 'rag' | 'wiki') {
  if (target === 'rag') {
    ragEnabled.value = !ragEnabled.value;
    if (!ragEnabled.value && !wikiEnabled.value) ragEnabled.value = true;
  } else {
    wikiEnabled.value = !wikiEnabled.value;
    if (!ragEnabled.value && !wikiEnabled.value) wikiEnabled.value = true;
  }
}

function toggleChip(list: string[], val: string) {
  const idx = list.indexOf(val);
  if (idx >= 0) list.splice(idx, 1);
  else list.push(val);
}

async function runChunkPreview() {
  if (!sampleText.value.trim()) return;
  previewing.value = true;
  try {
    const markers = markersText.value.split(',').map((s) => s.trim()).filter(Boolean);
    const res = await api<{ total: number; chunks: ChunkPreviewItem[] }>('/api/chunk-preview', {
      method: 'POST',
      body: JSON.stringify({
        text: sampleText.value,
        chunk_size: chunkSize.value,
        chunk_overlap: chunkOverlap.value,
        split_markers: markers.length ? markers : ['\\n\\n', '\\n', '。'],
        keep_separator: keepSeparator.value,
      }),
    });
    previewChunks.value = res.chunks;
  } finally {
    previewing.value = false;
  }
}

async function refreshProfile() {
  if (!props.initialKb) return;
  generatingProfile.value = true;
  try {
    const res = await api<{ generated_profile: string }>(`/api/kbs/${props.initialKb.id}/profile/generate`, { method: 'POST' });
    generatedProfile.value = res.generated_profile;
  } finally {
    generatingProfile.value = false;
  }
}

async function reindexAll() {
  if (!props.initialKb || !confirm('按已保存的配置重建当前分段和 Wiki 索引？将保留人工校订、禁用状态和修订记录。')) return;
  reindexing.value = true;
  try {
    const res = await api<{ queued_documents: number }>(`/api/kbs/${props.initialKb.id}/reindex`, { method: 'POST' });
    statusMsg.value = `已提交索引重建（${res.queued_documents} 个文档及 Wiki）。`;
    emit('reindexed');
  } catch (e) {
    statusMsg.value = (e as Error).message;
  } finally {
    reindexing.value = false;
  }
}

async function submitForm() {
  if (!name.value.trim()) {
    activeSection.value = 'basic';
    errorMsg.value = '请输入知识库名称。';
    return;
  }
  submitting.value = true;
  errorMsg.value = '';
  try {
    const markers = markersText.value.split(',').map((s) => s.trim()).filter(Boolean);
    const relTags = extractTagsText.value.split(',').map((s) => s.trim()).filter(Boolean);
    const payload = {
      name: name.value.trim(),
      description: description.value.trim(),
      kb_type: kbType.value,
      embedding_model_id: embeddingModelId.value,
      chat_model_id: chatModelId.value,
      vlm_model_id: vlmModelId.value,
      chunking_config: {
        enable_parent_child: parentChild.value,
        child_chunk_size: childSize.value,
        chunk_size: chunkSize.value,
        chunk_overlap: chunkOverlap.value,
        split_markers: markers.length ? markers : ['\\n\\n', '\\n', '。'],
        keep_separator: keepSeparator.value,
      },
      indexing_config: {
        vector_enabled: ragEnabled.value ? vectorEnabled.value : false,
        keyword_enabled: ragEnabled.value ? keywordEnabled.value : false,
        wiki_enabled: wikiEnabled.value,
        graph_enabled: graphEnabled.value,
      },
      ocr_config: {
        engine: ocrEngine.value,
        vlm_model_id: vlmModelId.value,
      },
      question_gen_config: {
        enabled: qgenEnabled.value,
        question_count: qgenCount.value,
      },
      profile_config: { enabled: profileEnabled.value },
      auto_tag_config: { enabled: autoTagEnabled.value },
      extract_config: {
        enabled: extractEnabled.value,
        tags: relTags.length ? relTags : ['包含', '属于', '适用于', '前置步骤', '依据'],
        text: extractSampleText.value,
        nodes: props.initialKb?.extract_config?.nodes || [],
        relations: props.initialKb?.extract_config?.relations || [],
      },
      is_initialized: true,
    };

    let saved: KnowledgeBase;
    if (isEdit.value && props.initialKb) {
      saved = await api<KnowledgeBase>(`/api/kbs/${props.initialKb.id}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      });
    } else {
      saved = await api<KnowledgeBase>('/api/kbs', {
        method: 'POST',
        body: JSON.stringify({
          ...payload,
          preset_tags: presetTags.value,
          preset_wiki_folders: wikiEnabled.value ? presetWikiFolders.value : [],
        }),
      });
    }
    emit('saved', saved);
  } catch (e) {
    errorMsg.value = (e as Error).message;
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <div class="modal-overlay" @click.self="emit('close')">
    <div class="settings-modal-shell">
      <!-- Left Vertical Grouped Nav -->
      <aside class="settings-modal-nav">
        <h2 class="settings-modal-title">{{ isEdit ? '知识库设置' : '新建知识库' }}</h2>
        <div v-for="grp in navGroups" :key="grp.title">
          <div class="settings-nav-group-label">{{ grp.title }}</div>
          <button
            v-for="item in grp.items"
            :key="item.key"
            type="button"
            :class="['settings-nav-item', { active: activeSection === item.key }]"
            @click="activeSection = item.key"
          >
            <Info v-if="item.key === 'basic'" :size="15" />
            <Cpu v-else-if="item.key === 'models'" :size="15" />
            <Database v-else-if="item.key === 'vector_store'" :size="15" />
            <FileSearch v-else-if="item.key === 'parser'" :size="15" />
            <Scissors v-else-if="item.key === 'chunking'" :size="15" />
            <ImageIcon v-else-if="item.key === 'image'" :size="15" />
            <Volume2 v-else-if="item.key === 'audio'" :size="15" />
            <Share2 v-else-if="item.key === 'graph'" :size="15" />
            <SlidersHorizontal v-else-if="item.key === 'advanced'" :size="15" />
            <HardDrive v-else :size="15" />
            <span>{{ item.label }}</span>
          </button>
        </div>
      </aside>

      <!-- Right Form Content -->
      <div class="settings-modal-main">
        <div class="settings-modal-header">
          <div>
            <h3>{{ sectionHeaderMap[activeSection].title }}</h3>
            <p>{{ sectionHeaderMap[activeSection].subtitle }}</p>
          </div>
          <button class="icon-btn" @click="emit('close')"><X :size="18" /></button>
        </div>

        <div class="settings-modal-body">
          <!-- 1. 基本信息 (Exact Screenshot 2 Layout) -->
          <div v-if="activeSection === 'basic'" style="display: grid; gap: 18px;">
            <div>
              <label class="field-label">知识库类型 <span style="color: #ef4444;">*</span></label>
              <div style="display: inline-flex; gap: 8px;">
                <button
                  type="button"
                  class="btn btn-sm"
                  :disabled="isEdit"
                  :class="{ 'btn-primary': kbType === 'document' }"
                  @click="kbType = 'document'"
                >
                  文档
                </button>
                <button
                  type="button"
                  class="btn btn-sm"
                  :disabled="isEdit"
                  :class="{ 'btn-primary': kbType === 'faq' }"
                  @click="kbType = 'faq'"
                >
                  问答
                </button>
              </div>
              <p class="field-hint">
                FAQ 类型适合结构化问答数据；文档型支持文件解析与分块；Wiki 侧重由 LLM 自动构建互联知识页面。
              </p>
            </div>

            <div>
              <label class="field-label">索引策略 <span style="color: #ef4444;">*</span></label>
              <p class="field-hint" style="margin: 0 0 8px;">配置文档上传后的处理策略，可以独立开启或关闭每种索引方式</p>
              <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px;">
                <div
                  style="border-radius: 9px; padding: 12px 14px; cursor: pointer; transition: all 0.15s;"
                  :style="ragEnabled ? 'border: 1.5px solid var(--accent); background: #f2fcf6;' : 'border: 1px solid var(--border); background: #fff;'"
                  @click="selectStrategy('rag')"
                >
                  <div style="display: flex; align-items: center; gap: 8px; font-size: 13.5px; font-weight: 600; margin-bottom: 6px;">
                    <span
                      style="width: 16px; height: 16px; border-radius: 4px; display: grid; place-items: center; font-size: 11px;"
                      :style="ragEnabled ? 'background: var(--accent); color: #fff;' : 'border: 1px solid #cbd5e1;'"
                    >
                      <Check v-if="ragEnabled" :size="12" />
                    </span>
                    <span>RAG 检索</span>
                  </div>
                  <div style="font-size: 12px; color: var(--text-muted); line-height: 1.45;">
                    对文档进行分块、向量化和关键词索引，支持混合检索
                  </div>
                </div>

                <div
                  style="border-radius: 9px; padding: 12px 14px; cursor: pointer; transition: all 0.15s;"
                  :style="wikiEnabled ? 'border: 1.5px solid var(--accent); background: #f2fcf6;' : 'border: 1px solid var(--border); background: #fff;'"
                  @click="selectStrategy('wiki')"
                >
                  <div style="display: flex; align-items: center; gap: 8px; font-size: 13.5px; font-weight: 600; margin-bottom: 6px;">
                    <span
                      style="width: 16px; height: 16px; border-radius: 4px; display: grid; place-items: center; font-size: 11px;"
                      :style="wikiEnabled ? 'background: var(--accent); color: #fff;' : 'border: 1px solid #cbd5e1;'"
                    >
                      <Check v-if="wikiEnabled" :size="12" />
                    </span>
                    <span>Wiki 知识库</span>
                    <span class="badge badge-green" style="font-size: 10px; padding: 1px 5px;">NEW</span>
                  </div>
                  <div style="font-size: 12px; color: var(--text-muted); line-height: 1.45;">
                    支持双向链接、关系图谱与 LLM 自动编译互联 Wiki 知识体系
                  </div>
                </div>
              </div>
            </div>

            <div>
              <label class="field-label">知识库名称 <span style="color: #ef4444;">*</span></label>
              <input v-model.trim="name" class="input" maxlength="120" placeholder="请输入知识库名称" />
            </div>

            <div>
              <label class="field-label">知识库描述</label>
              <div style="position: relative;">
                <textarea
                  v-model="description"
                  rows="3"
                  maxlength="200"
                  class="textarea"
                  placeholder="请输入知识库描述（可选）"
                ></textarea>
                <span style="position: absolute; right: 10px; bottom: 8px; font-size: 11px; color: var(--text-muted);">
                  {{ description.length }}/200
                </span>
              </div>
            </div>
          </div>

          <!-- 2. 模型配置 -->
          <div v-else-if="activeSection === 'models'" style="display: grid; gap: 16px;">
            <div>
              <label class="field-label">Embedding 向量模型 <span style="color: #ef4444;">*</span></label>
              <div style="display: flex; gap: 8px;">
                <select v-model="embeddingModelId" :disabled="initialKb?.embedding_locked" class="select">
                  <option value="">{{ embModels.length ? '跟随系统默认向量模型' : '未配置向量模型（请先添加）' }}</option>
                  <option v-for="m in embModels" :key="m.id" :value="m.id">
                    {{ m.name }} {{ m.dimension ? `(${m.dimension}维)` : '' }}
                  </option>
                </select>
                <button type="button" class="btn btn-sm" style="white-space: nowrap;" @click="emit('open-models', 'embedding')">
                  <Plus :size="13" /> 配置模型
                </button>
              </div>
              <p class="field-hint">已有向量的知识库会锁定模型。需要更换时，请新建知识库并重新导入。</p>
            </div>

            <div>
              <label class="field-label">对话 / 摘要模型 (LLM)</label>
              <div style="display: flex; gap: 8px;">
                <select v-model="chatModelId" class="select">
                  <option value="">{{ chatModels.length ? '跟随系统默认对话模型' : '未配置对话模型' }}</option>
                  <option v-for="m in chatModels" :key="m.id" :value="m.id">{{ m.name }}</option>
                </select>
                <button type="button" class="btn btn-sm" style="white-space: nowrap;" @click="emit('open-models', 'chat')">
                  <Plus :size="13" /> 配置模型
                </button>
              </div>
              <p class="field-hint">用于生成文档摘要、AI 编译 Wiki 词条、知识图谱抽取及问题生成增强。</p>
            </div>
          </div>

          <!-- 3. 向量存储 -->
          <div v-else-if="activeSection === 'vector_store'" style="display: grid; gap: 14px;">
            <div style="border: 1px solid var(--border); border-radius: 8px; padding: 14px; background: #fafafa;">
              <strong style="font-size: 13.5px; display: block; margin-bottom: 6px;">本机 SQLite 混合检索存储</strong>
              <p class="field-hint" style="margin: 0;">
                采用单机零依赖的 SQLite WAL + FTS5 中文分词全文索引 + sqlite-vec 余弦检索，数据保存在本机用户目录 `UniversityPartyAI\party-ai.sqlite`。
              </p>
            </div>
            <div style="display: flex; gap: 20px; font-size: 13px;">
              <label style="display: flex; align-items: center; gap: 6px;"><input v-model="vectorEnabled" type="checkbox" /> 启用向量语义检索</label>
              <label style="display: flex; align-items: center; gap: 6px;"><input v-model="keywordEnabled" type="checkbox" /> 启用 FTS5 中文关键词检索</label>
            </div>
          </div>

          <!-- 4. 解析引擎 -->
          <div v-else-if="activeSection === 'parser'" style="display: grid; gap: 12px;">
            <div style="border: 1px solid var(--border); border-radius: 8px; padding: 14px; background: #fafafa;">
              <strong style="font-size: 13.5px; display: block; margin-bottom: 6px;">内置多格式文档解析引擎</strong>
              <p class="field-hint" style="margin: 0;">
                支持 PDF（文字直接抽取 + 扫描页 200 DPI 自动转 OCR）、DOCX（保留标题与 Markdown 表格）、XLSX/CSV、PPTX、TXT、Markdown、HTML 及在线网页 URL 抓取，并自动提取文档内嵌插图。
              </p>
            </div>
          </div>

          <!-- 5. 分块设置 -->
          <div v-else-if="activeSection === 'chunking'" style="display: grid; gap: 14px;">
            <div style="display: flex; gap: 8px; flex-wrap: wrap;">
              <button type="button" class="btn btn-sm" @click="chunkSize = 300; chunkOverlap = 40">精细法规 (300 / 40)</button>
              <button type="button" class="btn btn-sm" @click="chunkSize = 512; chunkOverlap = 50">标准通用 (512 / 50)</button>
              <button type="button" class="btn btn-sm" @click="chunkSize = 1000; chunkOverlap = 100">长文研报 (1000 / 100)</button>
            </div>
            <div style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px;">
              <div>
                <label class="field-label">分段长度</label>
                <input v-model.number="chunkSize" type="number" min="100" max="4096" class="input" />
              </div>
              <div>
                <label class="field-label">重叠字符</label>
                <input v-model.number="chunkOverlap" type="number" min="0" max="1024" class="input" />
              </div>
              <div>
                <label class="field-label">切分标记</label>
                <input v-model="markersText" class="input" />
              </div>
            </div>
            <label style="display: flex; align-items: center; gap: 6px; font-size: 13px;">
              <input v-model="keepSeparator" type="checkbox" /> 保留切分分隔符
            </label>
            <label><input v-model="parentChild" type="checkbox" /> 父子分块检索</label>
            <label v-if="parentChild" class="field-label">子段长度（字）
              <input v-model.number="childSize" type="number" min="80" max="1024" class="input" />
            </label>
            <p class="field-hint">短片段参与检索，引用保留完整原段。开启后会增加向量生成量。已有资料保存设置后需重建索引。</p>

            <div style="border: 1px solid var(--border); border-radius: 8px; padding: 12px; background: #fafafa;">
              <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
                <strong style="font-size: 12.5px;">分段效果试切预览</strong>
                <button type="button" class="btn btn-sm" :disabled="previewing" @click="runChunkPreview">
                  <Play :size="12" /> {{ previewing ? '预览中…' : '试切预览' }}
                </button>
              </div>
              <textarea v-model="sampleText" rows="3" class="textarea" style="font-size: 12px; margin-bottom: 8px;"></textarea>
              <div v-if="previewChunks.length" style="display: flex; flex-direction: column; gap: 6px; max-height: 130px; overflow-y: auto;">
                <div v-for="pc in previewChunks" :key="pc.chunk_index" style="background: #fff; border: 1px solid var(--border-soft); border-radius: 6px; padding: 6px 9px; font-size: 12px;">
                  <span class="badge badge-green">#{{ pc.chunk_index + 1 }}</span>
                  <span class="badge" style="margin-left: 4px;">{{ pc.length }} 字</span>
                  <div style="margin-top: 4px; color: var(--text-secondary);">{{ pc.content }}</div>
                </div>
              </div>
            </div>
          </div>

          <!-- 6. 图像处理 -->
          <div v-else-if="activeSection === 'image'" style="display: grid; gap: 14px;">
            <div>
              <label class="field-label">OCR 与多模态图像识别引擎</label>
              <select v-model="ocrEngine" class="select">
                <option value="rapidocr">本地离线 RapidOCR（内置默认，免密钥）</option>
                <option value="vlm">视觉大模型 VLM API（适合印章叠字与复杂图表）</option>
                <option value="disabled">关闭图片与扫描件 OCR</option>
              </select>
            </div>
            <div v-if="ocrEngine === 'vlm'">
              <label class="field-label">VLM 视觉模型</label>
              <div style="display: flex; gap: 8px;">
                <select v-model="vlmModelId" class="select">
                  <option value="">跟随系统默认 VLM 模型</option>
                  <option v-for="m in vlmModels" :key="m.id" :value="m.id">{{ m.name }}</option>
                </select>
                <button type="button" class="btn btn-sm" @click="emit('open-models', 'vlm')">配置 VLM</button>
              </div>
            </div>
          </div>

          <!-- 7. 音频处理 -->
          <div v-else-if="activeSection === 'audio'" style="display: grid; gap: 12px;">
            <div style="border: 1px solid var(--border); border-radius: 8px; padding: 14px; background: #fafafa;">
              <strong style="font-size: 13.5px; display: block; margin-bottom: 6px;">音频转写（当前未启用）</strong>
              <p class="field-hint" style="margin: 0;">
                当前高校党建知识库以党章党规文本、PDF/Word 公文及扫描件图片为主；如需音频会议纪要，建议先转为文字文档上传。
              </p>
            </div>
          </div>

          <!-- 8. 知识图谱 -->
          <div v-else-if="activeSection === 'graph'" style="display: grid; gap: 14px;">
            <label style="display: flex; align-items: center; gap: 8px; font-size: 13px; font-weight: 600;">
              <input v-model="graphEnabled" type="checkbox" @change="() => { if (graphEnabled) extractEnabled = true; }" />
              启用知识图谱与 GraphRAG 检索增强
            </label>
            <label style="display: flex; align-items: center; gap: 8px; font-size: 13px;">
              <input v-model="extractEnabled" type="checkbox" />
              文档入库时自动调用对话模型抽取实体与关系
            </label>
            <div>
              <label class="field-label">引导关系类型标签（逗号分隔）</label>
              <input v-model="extractTagsText" class="input" placeholder="包含,属于,适用于,前置步骤,依据" />
            </div>
            <div>
              <label class="field-label">Few-Shot 引导示例文本（可选）</label>
              <textarea v-model="extractSampleText" rows="3" class="textarea" placeholder="粘贴一段典型规定文本引导抽取格式…"></textarea>
            </div>
          </div>

          <!-- 9. 高级设置 -->
          <div v-else-if="activeSection === 'advanced'" style="display: grid; gap: 14px;">
            <div style="display: grid; gap: 10px; font-size: 13px;">
              <label style="display: flex; align-items: center; gap: 8px;">
                <input v-model="qgenEnabled" type="checkbox" /> 启用「问题生成增强」（入库时为分段生成关联问句）
              </label>
              <label style="display: flex; align-items: center; gap: 8px;">
                <input v-model="profileEnabled" type="checkbox" /> 入库自动提炼文档结构化画像
              </label>
              <label style="display: flex; align-items: center; gap: 8px;">
                <input v-model="autoTagEnabled" type="checkbox" /> 入库自动匹配知识库标签
              </label>
            </div>

            <template v-if="!isEdit">
              <div>
                <label class="field-label">初始化常用标签</label>
                <div style="display: flex; flex-wrap: wrap; gap: 6px;">
                  <button
                    v-for="t in ['党章党规', '发展党员', '组织生活', '高校通知', '党费管理']"
                    :key="t"
                    type="button"
                    class="btn btn-sm"
                    :class="{ 'btn-primary': presetTags.includes(t) }"
                    @click="toggleChip(presetTags, t)"
                  >
                    {{ t }}
                  </button>
                </div>
              </div>
              <div v-if="wikiEnabled">
                <label class="field-label">初始化 Wiki 初始目录</label>
                <div style="display: flex; flex-wrap: wrap; gap: 6px;">
                  <button
                    v-for="wf in ['制度总则', '办事流程', '常见问答']"
                    :key="wf"
                    type="button"
                    class="btn btn-sm"
                    :class="{ 'btn-primary': presetWikiFolders.includes(wf) }"
                    @click="toggleChip(presetWikiFolders, wf)"
                  >
                    {{ wf }}
                  </button>
                </div>
              </div>
            </template>

            <div v-else style="border: 1px solid var(--border); border-radius: 8px; padding: 12px; background: #fafafa;">
              <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
                <strong style="font-size: 13px;">AI 知识库智能画像</strong>
                <button type="button" class="btn btn-sm" :disabled="generatingProfile" @click="refreshProfile">
                  <Sparkles :size="12" /> {{ generatingProfile ? '生成中…' : '生成 / 刷新画像' }}
                </button>
              </div>
              <p class="field-hint" style="margin: 0;">{{ generatedProfile || '尚未生成，点击右侧按钮一键生成。' }}</p>
            </div>
          </div>

          <!-- 10. 存储引擎 -->
          <div v-else-if="activeSection === 'storage'" style="display: grid; gap: 14px;">
            <div style="border: 1px solid var(--border); border-radius: 8px; padding: 14px; background: #fafafa;">
              <strong style="font-size: 13.5px; display: block; margin-bottom: 6px;">本机文件存储目录</strong>
              <p class="field-hint" style="margin: 0;">
                上传原件与文档提取插图集中保存在本机 <code>%LOCALAPPDATA%\UniversityPartyAI\uploads</code> 与 <code>images</code> 目录，支持下载与一致性快照备份。
              </p>
            </div>
            <div v-if="isEdit" style="display: flex; align-items: center; gap: 12px;">
              <button type="button" class="btn" :disabled="reindexing" @click="reindexAll">
                <RefreshCw :size="14" /> {{ reindexing ? '提交中…' : '一键重建全库索引' }}
              </button>
              <span v-if="statusMsg" style="font-size: 12.5px; color: var(--accent);">{{ statusMsg }}</span>
            </div>
          </div>

          <p v-if="errorMsg" style="color: #dc2626; font-size: 12.5px; margin: 12px 0 0;">{{ errorMsg }}</p>
        </div>

        <div class="settings-modal-footer">
          <button type="button" class="btn" @click="emit('close')">取消</button>
          <button type="button" class="btn btn-primary" :disabled="submitting" @click="submitForm">
            {{ submitting ? '提交中…' : (isEdit ? '保存设置' : '创建知识库') }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
