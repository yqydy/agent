<script setup lang="ts">
import { ref, computed } from 'vue';
import { X, CheckCircle2, AlertTriangle, Settings, Play, ArrowRight, ArrowLeft } from 'lucide-vue-next';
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
}>();

const step = ref(1);
const isEdit = computed(() => Boolean(props.initialKb));

// Step 1
const name = ref(props.initialKb?.name || '');
const description = ref(props.initialKb?.description || '');
const kbType = ref<KbType>(props.initialKb?.kb_type || 'document');
const presetTags = ref<string[]>(['党章党规', '发展党员', '组织生活']);
const presetWikiFolders = ref<string[]>(['制度总则', '办事流程']);
const customTagInput = ref('');
const customWikiInput = ref('');

// Step 2
const embModels = computed(() => props.models.filter((m) => m.type === 'embedding'));
const chatModels = computed(() => props.models.filter((m) => m.type === 'chat'));
const vlmModels = computed(() => props.models.filter((m) => m.type === 'vlm'));

const embeddingModelId = ref(
  props.initialKb?.embedding_model_id || embModels.value.find((m) => m.is_default)?.id || embModels.value[0]?.id || '',
);
const chatModelId = ref(
  props.initialKb?.chat_model_id || chatModels.value.find((m) => m.is_default)?.id || chatModels.value[0]?.id || '',
);
const ocrEngine = ref<'rapidocr' | 'vlm' | 'disabled'>(props.initialKb?.ocr_config?.engine || 'rapidocr');
const vlmModelId = ref(props.initialKb?.ocr_config?.vlm_model_id || vlmModels.value.find((m) => m.is_default)?.id || '');

// Step 3: Chunking, Preview & Indexing
const chunkSize = ref(props.initialKb?.chunking_config?.chunk_size || 512);
const chunkOverlap = ref(props.initialKb?.chunking_config?.chunk_overlap || 50);
const markersText = ref(
  props.initialKb?.chunking_config?.split_markers?.map((m) => m.replace(/\n/g, '\\n')).join(',') || '\\n\\n,\\n,。',
);
const keepSeparator = ref(props.initialKb?.chunking_config?.keep_separator ?? true);
const vectorEnabled = ref(props.initialKb?.indexing_config?.vector_enabled ?? true);
const keywordEnabled = ref(props.initialKb?.indexing_config?.keyword_enabled ?? true);
const wikiEnabled = ref(props.initialKb?.indexing_config?.wiki_enabled ?? true);
const graphEnabled = ref(props.initialKb?.indexing_config?.graph_enabled ?? false);
const qgenEnabled = ref(props.initialKb?.question_gen_config?.enabled ?? false);
const profileEnabled = ref(props.initialKb?.profile_config?.enabled ?? true);
const autoTagEnabled = ref(props.initialKb?.auto_tag_config?.enabled ?? false);

const sampleText = ref(
  '# 第一章 发展党员工作原则\n发展党员工作应当把政治标准放在首位，坚持慎重发展、均衡发展，有领导、有计划地进行。\n\n# 第二章 入党积极分子培养\n入党申请人递交入党申请书后，党支部应当在一个月内派人同入党申请人谈话，了解基本情况。经过一年以上培养教育和考察，方可列为发展对象。',
);
const previewChunks = ref<ChunkPreviewItem[]>([]);
const previewing = ref(false);

// Step 4: Graph Extraction
const extractEnabled = ref(props.initialKb?.extract_config?.enabled ?? false);
const extractTagsText = ref(
  (props.initialKb?.extract_config?.tags || ['包含', '属于', '适用于', '前置步骤', '依据']).join(','),
);
const extractSampleText = ref(props.initialKb?.extract_config?.text || '');

const submitting = ref(false);
const errorMsg = ref('');

function toggleChip(list: string[], item: string) {
  const idx = list.indexOf(item);
  if (idx >= 0) list.splice(idx, 1);
  else list.push(item);
}

function addCustomTag() {
  const v = customTagInput.value.trim();
  if (v && !presetTags.value.includes(v)) presetTags.value.push(v);
  customTagInput.value = '';
}

function addCustomWikiFolder() {
  const v = customWikiInput.value.trim();
  if (v && !presetWikiFolders.value.includes(v)) presetWikiFolders.value.push(v);
  customWikiInput.value = '';
}

function applyChunkPreset(size: number, overlap: number) {
  chunkSize.value = size;
  chunkOverlap.value = overlap;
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

async function submitWizard() {
  if (!name.value.trim()) {
    step.value = 1;
    errorMsg.value = '请填写知识库名称。';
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
        chunk_size: chunkSize.value,
        chunk_overlap: chunkOverlap.value,
        split_markers: markers.length ? markers : ['\\n\\n', '\\n', '。'],
        keep_separator: keepSeparator.value,
      },
      indexing_config: {
        vector_enabled: vectorEnabled.value,
        keyword_enabled: keywordEnabled.value,
        wiki_enabled: wikiEnabled.value,
        graph_enabled: graphEnabled.value,
      },
      ocr_config: {
        engine: ocrEngine.value,
        vlm_model_id: vlmModelId.value,
      },
      question_gen_config: {
        enabled: qgenEnabled.value,
        question_count: 3,
      },
      profile_config: { enabled: profileEnabled.value },
      auto_tag_config: { enabled: autoTagEnabled.value },
      extract_config: {
        enabled: extractEnabled.value,
        tags: relTags.length ? relTags : ['包含', '属于', '适用于', '前置步骤', '依据'],
        text: extractSampleText.value,
        nodes: [],
        relations: [],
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
          preset_wiki_folders: presetWikiFolders.value,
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
    <div class="modal-card" style="width: min(820px, 96vw);">
      <div class="modal-head">
        <h3>{{ isEdit ? `重新初始化知识库：${initialKb?.name}` : '新建知识库 · 初始化配置向导' }}</h3>
        <button class="icon-btn" @click="emit('close')"><X :size="18" /></button>
      </div>

      <!-- Stepper Bar -->
      <div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; padding: 12px 20px; background: var(--bg-sidebar); border-bottom: 1px solid var(--border); font-size: 12.5px;">
        <button
          v-for="(label, idx) in ['1. 基础与预设', '2. 模型与 OCR 绑定', '3. 分段预览与索引', '4. 图谱抽取与完成']"
          :key="idx"
          type="button"
          class="btn btn-sm"
          :class="{ 'btn-primary': step === idx + 1 }"
          @click="step = idx + 1"
        >
          {{ label }}
        </button>
      </div>

      <div class="modal-body" style="display: grid; gap: 16px;">
        <!-- Step 1 -->
        <template v-if="step === 1">
          <div>
            <label class="field-label">知识库名称</label>
            <input v-model.trim="name" class="input" required placeholder="例如：高校基层党建制度知识库" />
          </div>
          <div v-if="!isEdit">
            <label class="field-label">知识库类型</label>
            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px;">
              <label style="border: 1px solid var(--border); border-radius: 8px; padding: 10px; cursor: pointer; display: flex; gap: 8px;" :style="kbType === 'document' ? 'border-color:var(--accent);background:var(--accent-soft);' : ''">
                <input v-model="kbType" type="radio" value="document" />
                <div>
                  <strong style="font-size: 13px; display: block;">文档型知识库</strong>
                  <span style="font-size: 11.5px; color: var(--text-secondary);">文档上传解析、Wiki 维基、图谱与混合检索</span>
                </div>
              </label>
              <label style="border: 1px solid var(--border); border-radius: 8px; padding: 10px; cursor: pointer; display: flex; gap: 8px;" :style="kbType === 'faq' ? 'border-color:var(--accent);background:var(--accent-soft);' : ''">
                <input v-model="kbType" type="radio" value="faq" />
                <div>
                  <strong style="font-size: 13px; display: block;">问答型知识库 (FAQ)</strong>
                  <span style="font-size: 11.5px; color: var(--text-secondary);">标准问、相似问与标准答案精准匹配</span>
                </div>
              </label>
            </div>
          </div>
          <div>
            <label class="field-label">简介与适用范围</label>
            <textarea v-model="description" rows="2" class="textarea" placeholder="说明收录资料范围、适用学校或学年…"></textarea>
          </div>
          <template v-if="!isEdit">
            <div>
              <label class="field-label">初始化常用标签（点击增减）</label>
              <div style="display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px;">
                <button
                  v-for="t in ['党章党规', '发展党员', '组织生活', '高校通知', '党费管理', '换届选举']"
                  :key="t"
                  type="button"
                  class="btn btn-sm"
                  :class="{ 'btn-primary': presetTags.includes(t) }"
                  @click="toggleChip(presetTags, t)"
                >
                  {{ t }}
                </button>
              </div>
              <div style="display: flex; gap: 8px; max-width: 320px;">
                <input v-model="customTagInput" class="input" placeholder="追加自定义标签…" @keydown.enter.prevent="addCustomTag" />
                <button type="button" class="btn btn-sm" @click="addCustomTag">添加</button>
              </div>
            </div>
            <div>
              <label class="field-label">初始化 Wiki 初始目录</label>
              <div style="display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px;">
                <button
                  v-for="wf in ['制度总则', '办事流程', '常见问答', '参考规范']"
                  :key="wf"
                  type="button"
                  class="btn btn-sm"
                  :class="{ 'btn-primary': presetWikiFolders.includes(wf) }"
                  @click="toggleChip(presetWikiFolders, wf)"
                >
                  📁 {{ wf }}
                </button>
              </div>
              <div style="display: flex; gap: 8px; max-width: 320px;">
                <input v-model="customWikiInput" class="input" placeholder="追加 Wiki 目录…" @keydown.enter.prevent="addCustomWikiFolder" />
                <button type="button" class="btn btn-sm" @click="addCustomWikiFolder">添加</button>
              </div>
            </div>
          </template>
        </template>

        <!-- Step 2 -->
        <template v-else-if="step === 2">
          <div
            v-if="!embModels.length"
            style="padding: 12px 14px; border-radius: 10px; background: #fef3c7; border: 1px solid #fde68a; color: #92400e; display: flex; justify-content: space-between; align-items: center; gap: 10px;"
          >
            <div style="display: flex; align-items: center; gap: 8px; font-size: 13px;">
              <AlertTriangle :size="16" />
              <span>当前尚未配置 <strong>Embedding 向量模型</strong>，上传文档前必须先配置。</span>
            </div>
            <button type="button" class="btn btn-sm" @click="emit('open-models', 'embedding')">
              <Settings :size="13" /> 去配置向量模型
            </button>
          </div>

          <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 14px;">
            <div>
              <label class="field-label">向量模型 (Embedding) *</label>
              <select v-model="embeddingModelId" class="select">
                <option value="">{{ embModels.length ? '跟随系统默认 Embedding' : '未配置（请先添加）' }}</option>
                <option v-for="m in embModels" :key="m.id" :value="m.id">
                  {{ m.name }} {{ m.dimension ? `(${m.dimension}维)` : '' }} {{ m.verified_at ? '✓' : '' }}
                </option>
              </select>
            </div>
            <div>
              <label class="field-label">对话模型 (LLM · 用于摘要/Wiki/图谱)</label>
              <select v-model="chatModelId" class="select">
                <option value="">{{ chatModels.length ? '跟随系统默认对话模型' : '未配置' }}</option>
                <option v-for="m in chatModels" :key="m.id" :value="m.id">{{ m.name }}</option>
              </select>
            </div>
            <div>
              <label class="field-label">文档与扫描件 OCR 引擎</label>
              <select v-model="ocrEngine" class="select">
                <option value="rapidocr">本地离线 RapidOCR（默认推荐）</option>
                <option value="vlm">远程视觉大模型 VLM API</option>
                <option value="disabled">关闭图片/扫描件 OCR</option>
              </select>
            </div>
            <div v-if="ocrEngine === 'vlm'">
              <label class="field-label">VLM 视觉模型</label>
              <select v-model="vlmModelId" class="select">
                <option value="">跟随默认 VLM 模型</option>
                <option v-for="m in vlmModels" :key="m.id" :value="m.id">{{ m.name }}</option>
              </select>
            </div>
          </div>

          <div style="border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; background: #fafafa; font-size: 12.5px; display: grid; gap: 6px;">
            <div style="display: flex; align-items: center; gap: 8px;">
              <CheckCircle2 :size="15" :style="{ color: embModels.length ? 'var(--green)' : '#94a3b8' }" />
              <span>向量检索准备：{{ embModels.length ? 'Embedding 模型已就绪' : '缺少 Embedding 模型' }}</span>
            </div>
            <div style="display: flex; align-items: center; gap: 8px;">
              <CheckCircle2 :size="15" :style="{ color: chatModels.length ? 'var(--green)' : '#94a3b8' }" />
              <span>AI 编译 Wiki / 问答生成准备：{{ chatModels.length ? '对话模型已就绪' : '尚未配置对话模型（可选）' }}</span>
            </div>
            <div style="display: flex; align-items: center; gap: 8px;">
              <CheckCircle2 :size="15" style="color: var(--green);" />
              <span>本机离线 RapidOCR 与 SQLite FTS5 中文全文索引：已内置就绪</span>
            </div>
          </div>
        </template>

        <!-- Step 3 -->
        <template v-else-if="step === 3">
          <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
            <span class="field-label" style="margin: 0;">切片预设：</span>
            <button type="button" class="btn btn-sm" @click="applyChunkPreset(300, 40)">精细法规 (300字/40重叠)</button>
            <button type="button" class="btn btn-sm" @click="applyChunkPreset(512, 50)">标准通用 (512字/50重叠)</button>
            <button type="button" class="btn btn-sm" @click="applyChunkPreset(1000, 100)">长文研报 (1000字/100重叠)</button>
          </div>

          <div style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px;">
            <div>
              <label class="field-label">分段长度 (chunk_size)</label>
              <input v-model.number="chunkSize" type="number" min="100" max="4096" class="input" />
            </div>
            <div>
              <label class="field-label">重叠字数 (overlap)</label>
              <input v-model.number="chunkOverlap" type="number" min="0" max="1024" class="input" />
            </div>
            <div>
              <label class="field-label">切分标记（逗号分隔）</label>
              <input v-model="markersText" class="input" />
            </div>
          </div>

          <div style="display: flex; gap: 14px; flex-wrap: wrap; font-size: 12.5px;">
            <label><input v-model="keepSeparator" type="checkbox" /> 保留分隔符</label>
            <label><input v-model="vectorEnabled" type="checkbox" /> 向量索引</label>
            <label><input v-model="keywordEnabled" type="checkbox" /> FTS5 关键词索引</label>
            <label><input v-model="wikiEnabled" type="checkbox" /> 启用 Wiki 检索</label>
            <label><input v-model="graphEnabled" type="checkbox" /> 启用 GraphRAG</label>
            <label><input v-model="qgenEnabled" type="checkbox" /> 问题生成增强</label>
            <label><input v-model="profileEnabled" type="checkbox" /> 自动文档画像</label>
            <label><input v-model="autoTagEnabled" type="checkbox" /> 入库自动打标</label>
          </div>

          <!-- Live Chunking Preview -->
          <div style="border: 1px solid var(--border); border-radius: 10px; padding: 12px; background: #fafafa;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
              <strong style="font-size: 13px;">分段规则实时预览（上传文档前先试切）</strong>
              <button type="button" class="btn btn-sm" :disabled="previewing" @click="runChunkPreview">
                <Play :size="12" /> {{ previewing ? '预览中…' : '试切预览' }}
              </button>
            </div>
            <textarea v-model="sampleText" rows="3" class="textarea" style="font-size: 12px; margin-bottom: 8px;"></textarea>
            <div v-if="previewChunks.length" style="display: flex; flex-direction: column; gap: 6px; max-height: 150px; overflow-y: auto;">
              <div v-for="pc in previewChunks" :key="pc.chunk_index" style="background: #fff; border: 1px solid var(--border-soft); border-radius: 6px; padding: 7px 10px; font-size: 12px;">
                <span class="badge badge-accent">#{{ pc.chunk_index + 1 }}</span>
                <span v-if="pc.section_title" class="badge" style="margin-left: 4px;">{{ pc.section_title }}</span>
                <span class="badge" style="margin-left: 4px;">{{ pc.length }} 字</span>
                <div style="margin-top: 4px; color: var(--text-secondary);">{{ pc.content }}</div>
              </div>
            </div>
          </div>
        </template>

        <!-- Step 4 -->
        <template v-else>
          <label style="display: flex; align-items: center; gap: 8px; font-size: 13.5px; font-weight: 600;">
            <input v-model="extractEnabled" type="checkbox" @change="() => { if (extractEnabled) graphEnabled = true; }" />
            文档解析完成后自动抽取知识图谱实体与关系
          </label>
          <div>
            <label class="field-label">引导关系类型标签（逗号分隔）</label>
            <input v-model="extractTagsText" class="input" />
          </div>
          <div>
            <label class="field-label">Few-Shot 引导示例文本（可选）</label>
            <textarea v-model="extractSampleText" rows="3" class="textarea" placeholder="粘贴一段典型业务文本示例引导大模型抽取格式…"></textarea>
          </div>

          <div style="border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; background: #fafafa; font-size: 12.5px; line-height: 1.7;">
            <strong>配置总览：</strong><br />
            知识库「{{ name || '未命名' }}」（{{ kbType === 'faq' ? '问答型' : '文档型' }}） · 分段 {{ chunkSize }}/{{ chunkOverlap }} ·
            OCR：{{ ocrEngine }} · 索引：{{ [vectorEnabled && '向量', keywordEnabled && '全文', wikiEnabled && 'Wiki', graphEnabled && '图谱'].filter(Boolean).join(' + ') }}
          </div>
        </template>

        <p v-if="errorMsg" style="color: #dc2626; font-size: 12.5px; margin: 0;">{{ errorMsg }}</p>
      </div>

      <div class="modal-foot">
        <button v-if="step > 1" type="button" class="btn" @click="step--">
          <ArrowLeft :size="14" /> 上一步
        </button>
        <button type="button" class="btn" @click="emit('close')">取消</button>
        <button v-if="step < 4" type="button" class="btn btn-primary" @click="step++">
          下一步 <ArrowRight :size="14" />
        </button>
        <button v-else type="button" class="btn btn-primary" :disabled="submitting" @click="submitWizard">
          {{ submitting ? '提交中…' : (isEdit ? '保存初始化配置' : '完成创建并进入知识库') }}
        </button>
      </div>
    </div>
  </div>
</template>
