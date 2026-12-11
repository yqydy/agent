<script setup lang="ts">
import { ref, computed, onMounted } from 'vue';
import { X, Plus, Trash2, CheckCircle2, AlertCircle, Star, Zap, RefreshCw } from 'lucide-vue-next';
import { api, type ModelConfig, type ModelType, type ProviderPreset } from '../api/client';

const props = defineProps<{
  models: ModelConfig[];
  initialTab?: ModelType;
}>();

const emit = defineEmits<{
  (e: 'close'): void;
  (e: 'updated'): void;
}>();

const activeType = ref<ModelType>(props.initialTab || 'chat');
const providers = ref<ProviderPreset[]>([]);
const showForm = ref(false);
const editId = ref('');
const providerId = ref('deepseek');
const source = ref<'remote' | 'local'>('remote');
const name = ref('');
const baseUrl = ref('');
const modelName = ref('');
const apiKey = ref('');
const dimension = ref(0);
const isDefault = ref(false);
const saving = ref(false);
const testingId = ref('');
const fetchingRemote = ref(false);
const discoveredModels = ref<string[]>([]);
const testMsg = ref<{ ok: boolean; text: string } | null>(null);
const errorMsg = ref('');

const tabs: { key: ModelType; label: string; desc: string }[] = [
  { key: 'chat', label: '对话模型 (LLM)', desc: '用于知识库问答、问题改写、意图识别、Wiki 编译与知识图谱抽取。' },
  { key: 'embedding', label: '向量模型 (Embedding)', desc: '使用文档型/FAQ 知识库前必须配置，负责分段向量化与语义检索。' },
  { key: 'rerank', label: '重排模型 (Rerank)', desc: '可选配置标准 /rerank 接口，对混合检索结果进行 Cross-Encoder 精排。' },
  { key: 'vlm', label: '视觉与 OCR (VLM)', desc: '默认内置本地离线 RapidOCR；如需高精度版面识别，可配置视觉大模型 API。' },
];

const filteredModels = computed(() => props.models.filter((m) => m.type === activeType.value));
const currentTabInfo = computed(() => tabs.find((t) => t.key === activeType.value)!);
const currentPreset = computed(() => providers.value.find((p) => p.id === providerId.value) || null);
const suggestedModels = computed(() => currentPreset.value?.models?.[activeType.value] || []);

onMounted(async () => {
  providers.value = await api<ProviderPreset[]>('/api/models/providers');
});

function applyProviderPreset(pid: string) {
  providerId.value = pid;
  discoveredModels.value = [];
  const p = providers.value.find((x) => x.id === pid);
  if (!p) return;
  source.value = p.source;
  if (p.base_url) baseUrl.value = p.base_url;
  const sugg = p.models[activeType.value] || [];
  if (sugg.length && !editId.value) {
    modelName.value = sugg[0];
    if (!name.value) name.value = `${p.name.split(' ')[0]} · ${sugg[0]}`;
  }
}

function openCreate() {
  editId.value = '';
  providerId.value = activeType.value === 'embedding' || activeType.value === 'rerank' ? 'siliconflow' : 'deepseek';
  name.value = '';
  baseUrl.value = '';
  modelName.value = '';
  apiKey.value = '';
  dimension.value = 0;
  discoveredModels.value = [];
  isDefault.value = filteredModels.value.length === 0;
  errorMsg.value = '';
  testMsg.value = null;
  showForm.value = true;
  applyProviderPreset(providerId.value);
}

function openEdit(m: ModelConfig) {
  editId.value = m.id;
  providerId.value = m.provider || 'custom';
  source.value = m.source || 'remote';
  name.value = m.name;
  baseUrl.value = m.base_url;
  modelName.value = m.model_name;
  apiKey.value = '';
  dimension.value = m.dimension;
  isDefault.value = m.is_default;
  discoveredModels.value = [];
  errorMsg.value = '';
  testMsg.value = null;
  showForm.value = true;
}

async function fetchRemoteList() {
  if (!baseUrl.value.trim()) return;
  fetchingRemote.value = true;
  errorMsg.value = '';
  try {
    const res = await api<{ models: string[]; source: string }>('/api/models/fetch-remote', {
      method: 'POST',
      body: JSON.stringify({
        base_url: baseUrl.value.trim(),
        api_key: apiKey.value.trim(),
        source: source.value,
        model_id: editId.value || null,
      }),
    });
    discoveredModels.value = res.models;
    if (res.models.length && !modelName.value) {
      modelName.value = res.models[0];
    }
    testMsg.value = { ok: true, text: `已从 ${res.source === 'ollama' ? 'Ollama' : '远程接口'} 发现 ${res.models.length} 个可用模型。` };
  } catch (e) {
    errorMsg.value = (e as Error).message;
  } finally {
    fetchingRemote.value = false;
  }
}

async function saveModel() {
  saving.value = true;
  errorMsg.value = '';
  try {
    if (editId.value) {
      await api(`/api/models/${editId.value}`, {
        method: 'PATCH',
        body: JSON.stringify({
          name: name.value,
          provider: providerId.value,
          source: source.value,
          base_url: baseUrl.value,
          model_name: modelName.value,
          api_key: apiKey.value || undefined,
          dimension: dimension.value,
          is_default: isDefault.value,
        }),
      });
    } else {
      await api('/api/models', {
        method: 'POST',
        body: JSON.stringify({
          name: name.value,
          type: activeType.value,
          provider: providerId.value,
          source: source.value,
          base_url: baseUrl.value,
          model_name: modelName.value,
          api_key: apiKey.value,
          dimension: dimension.value,
          is_default: isDefault.value,
        }),
      });
    }
    showForm.value = false;
    emit('updated');
  } catch (e) {
    errorMsg.value = (e as Error).message;
  } finally {
    saving.value = false;
  }
}

async function setDefault(m: ModelConfig) {
  await api(`/api/models/${m.id}`, {
    method: 'PATCH',
    body: JSON.stringify({ is_default: true }),
  });
  emit('updated');
}

async function removeModel(m: ModelConfig) {
  if (!confirm(`确认删除模型“${m.name}”？`)) return;
  await api(`/api/models/${m.id}`, { method: 'DELETE' });
  emit('updated');
}

async function testSavedModel(m: ModelConfig) {
  testingId.value = m.id;
  testMsg.value = null;
  try {
    const res = await api<{ ok: boolean; latency_ms: number; detail: string; dimension?: number }>('/api/models/test', {
      method: 'POST',
      body: JSON.stringify({ id: m.id, type: m.type }),
    });
    testMsg.value = { ok: true, text: `「${m.name}」测试通过（${res.latency_ms}ms）：${res.detail}` };
    emit('updated');
  } catch (e) {
    testMsg.value = { ok: false, text: `「${m.name}」测试失败：${(e as Error).message}` };
  } finally {
    testingId.value = '';
  }
}

async function testDraftModel() {
  testingId.value = 'draft';
  testMsg.value = null;
  try {
    const res = await api<{ ok: boolean; latency_ms: number; detail: string; dimension?: number }>('/api/models/test', {
      method: 'POST',
      body: JSON.stringify({
        id: editId.value || null,
        type: activeType.value,
        base_url: baseUrl.value,
        model_name: modelName.value,
        api_key: apiKey.value,
      }),
    });
    if (res.dimension && activeType.value === 'embedding') {
      dimension.value = res.dimension;
    }
    testMsg.value = { ok: true, text: `连通正常（${res.latency_ms}ms）：${res.detail}` };
  } catch (e) {
    testMsg.value = { ok: false, text: (e as Error).message };
  } finally {
    testingId.value = '';
  }
}
</script>

<template>
  <div class="modal-overlay" @click.self="emit('close')">
    <div class="modal-card">
      <div class="modal-head">
        <h3>模型配置中心</h3>
        <button class="icon-btn" @click="emit('close')"><X :size="18" /></button>
      </div>

      <div style="display: flex; gap: 6px; padding: 12px 20px 0; border-bottom: 1px solid var(--border); background: var(--bg-sidebar); flex-wrap: wrap;">
        <button
          v-for="t in tabs"
          :key="t.key"
          class="btn btn-sm"
          :style="activeType === t.key ? 'border-bottom: 2px solid var(--accent); color: var(--accent); border-radius: 6px 6px 0 0; font-weight: 600;' : 'border-color: transparent; background: transparent;'"
          @click="activeType = t.key; showForm = false; testMsg = null"
        >
          {{ t.label }}
          <span class="badge" style="margin-left: 2px;">{{ models.filter((m) => m.type === t.key).length }}</span>
        </button>
      </div>

      <div class="modal-body">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; gap: 12px;">
          <p style="margin: 0; font-size: 12.5px; color: var(--text-secondary);">{{ currentTabInfo.desc }}</p>
          <button class="btn btn-primary btn-sm" @click="openCreate" style="white-space: nowrap;">
            <Plus :size="14" /> 添加模型
          </button>
        </div>

        <div
          v-if="activeType === 'vlm'"
          style="padding: 10px 12px; border-radius: 8px; background: #f0fdf4; border: 1px solid #bbf7d0; font-size: 12.5px; color: #166534; margin-bottom: 14px;"
        >
          本机已内置离线 <strong>RapidOCR</strong> 引擎，无需 API Key 即可直接识别扫描版 PDF 与图片；如需使用远程视觉大模型，请在下方添加 VLM 配置。
        </div>

        <div
          v-if="testMsg"
          style="padding: 10px 12px; border-radius: 8px; margin-bottom: 12px; font-size: 12.5px; display: flex; align-items: center; gap: 8px;"
          :style="testMsg.ok ? 'background:#f0fdf4;border:1px solid #bbf7d0;color:#166534;' : 'background:#fef2f2;border:1px solid #fecaca;color:#991b1b;'"
        >
          <CheckCircle2 v-if="testMsg.ok" :size="15" />
          <AlertCircle v-else :size="15" />
          <span>{{ testMsg.text }}</span>
        </div>

        <form v-if="showForm" style="border: 1px solid var(--border); border-radius: 10px; padding: 14px; margin-bottom: 16px; background: #fafafa;" @submit.prevent="saveModel">
          <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px;">
            <div>
              <label class="field-label">服务商预设</label>
              <select :value="providerId" class="select" @change="applyProviderPreset(($event.target as HTMLSelectElement).value)">
                <option v-for="p in providers" :key="p.id" :value="p.id">{{ p.name }}</option>
              </select>
            </div>
            <div>
              <label class="field-label">部署方式</label>
              <select v-model="source" class="select">
                <option value="remote">远程云端 API</option>
                <option value="local">本机 / 内网服务（如 Ollama）</option>
              </select>
            </div>

            <div style="grid-column: span 2;">
              <label class="field-label">Base URL</label>
              <div style="display: flex; gap: 8px;">
                <input v-model.trim="baseUrl" type="url" class="input" required placeholder="例如 https://api.deepseek.com/v1 或 http://127.0.0.1:11434/v1" />
                <button type="button" class="btn btn-sm" style="white-space: nowrap;" :disabled="fetchingRemote || !baseUrl" @click="fetchRemoteList">
                  <RefreshCw :size="13" /> {{ fetchingRemote ? '拉取中…' : '拉取模型列表' }}
                </button>
              </div>
            </div>

            <div>
              <label class="field-label">API Key {{ source === 'local' ? '（本机 Ollama 可留空）' : '' }}</label>
              <input v-model="apiKey" type="password" class="input" autocomplete="off" :placeholder="editId ? '留空保留原密钥' : (source === 'local' ? '可留空' : '填写 API Key')" />
            </div>
            <div>
              <label class="field-label">显示名称</label>
              <input v-model.trim="name" class="input" required placeholder="如：DeepSeek / bge-m3" />
            </div>

            <div style="grid-column: span 2;">
              <label class="field-label">模型 ID（model）</label>
              <input v-model.trim="modelName" class="input" required placeholder="如：deepseek-chat / BAAI/bge-m3 / nomic-embed-text" />
              <div v-if="discoveredModels.length || suggestedModels.length" style="display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px;">
                <span style="font-size: 11px; color: var(--text-muted); line-height: 22px;">快捷选用：</span>
                <button
                  v-for="sm in (discoveredModels.length ? discoveredModels.slice(0, 12) : suggestedModels)"
                  :key="sm"
                  type="button"
                  class="badge"
                  style="cursor: pointer; border: 1px solid var(--border); background: #fff;"
                  @click="modelName = sm; if (!name) name = sm"
                >
                  {{ sm }}
                </button>
              </div>
            </div>

            <div v-if="activeType === 'embedding'">
              <label class="field-label">向量维度（测试连通可自动探测）</label>
              <input v-model.number="dimension" type="number" min="0" class="input" />
            </div>
          </div>
          <label style="display: flex; align-items: center; gap: 8px; margin-top: 12px; font-size: 12.5px; cursor: pointer;">
            <input v-model="isDefault" type="checkbox" /> 设为该类型默认模型
          </label>
          <p v-if="errorMsg" style="color: #dc2626; font-size: 12px; margin: 8px 0 0;">{{ errorMsg }}</p>
          <div style="display: flex; justify-content: flex-end; gap: 8px; margin-top: 14px;">
            <button type="button" class="btn btn-sm" :disabled="testingId === 'draft'" @click="testDraftModel">
              <Zap :size="13" /> {{ testingId === 'draft' ? '测试中…' : '测试连通' }}
            </button>
            <button type="button" class="btn btn-sm" @click="showForm = false">取消</button>
            <button type="submit" class="btn btn-primary btn-sm" :disabled="saving">保存</button>
          </div>
        </form>

        <div v-if="!filteredModels.length" style="text-align: center; padding: 28px; color: var(--text-muted); font-size: 13px; border: 1px dashed var(--border); border-radius: 10px;">
          暂未配置此类型模型
        </div>

        <div style="display: flex; flex-direction: column; gap: 8px;">
          <div
            v-for="m in filteredModels"
            :key="m.id"
            style="border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; display: flex; justify-content: space-between; align-items: center; gap: 12px;"
          >
            <div style="min-width: 0;">
              <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
                <strong style="font-size: 14px;">{{ m.name }}</strong>
                <span v-if="m.is_default" class="badge badge-accent">默认</span>
                <span class="badge">{{ m.source === 'local' ? '本机' : '远程' }}</span>
                <span v-if="m.dimension" class="badge">{{ m.dimension }} 维</span>
                <span v-if="m.verified_at" class="badge badge-green">已验证连通</span>
                <span v-else-if="m.has_key" class="badge">已填密钥</span>
              </div>
              <div style="font-size: 12px; color: var(--text-muted); margin-top: 4px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">
                {{ m.model_name }} · {{ m.base_url }}
              </div>
            </div>
            <div style="display: flex; align-items: center; gap: 6px; flex-shrink: 0;">
              <button class="btn btn-sm" :disabled="testingId === m.id" @click="testSavedModel(m)">
                {{ testingId === m.id ? '测通中…' : '测试' }}
              </button>
              <button v-if="!m.is_default" class="btn btn-sm" title="设为默认" @click="setDefault(m)">
                <Star :size="13" />
              </button>
              <button class="btn btn-sm" @click="openEdit(m)">编辑</button>
              <button class="btn btn-sm btn-danger" @click="removeModel(m)">
                <Trash2 :size="13" />
              </button>
            </div>
          </div>
        </div>
      </div>

      <div class="modal-foot">
        <button class="btn" @click="emit('close')">关闭</button>
      </div>
    </div>
  </div>
</template>
