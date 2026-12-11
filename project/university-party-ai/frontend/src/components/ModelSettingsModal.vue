<script setup lang="ts">
import { ref, computed } from 'vue';
import { X, Plus, Trash2, CheckCircle2, AlertCircle, Star, Zap } from 'lucide-vue-next';
import { api, type ModelConfig, type ModelType } from '../api/client';

const props = defineProps<{
  models: ModelConfig[];
}>();

const emit = defineEmits<{
  (e: 'close'): void;
  (e: 'updated'): void;
}>();

const activeType = ref<ModelType>('chat');
const showForm = ref(false);
const editId = ref('');
const name = ref('');
const baseUrl = ref('');
const modelName = ref('');
const apiKey = ref('');
const dimension = ref(0);
const isDefault = ref(false);
const saving = ref(false);
const testingId = ref('');
const testMsg = ref<{ ok: boolean; text: string } | null>(null);
const errorMsg = ref('');

const tabs: { key: ModelType; label: string; desc: string }[] = [
  { key: 'chat', label: '对话模型 (LLM)', desc: '用于知识库问答、问题改写、意图识别与关联问题生成。' },
  { key: 'embedding', label: '向量模型 (Embedding)', desc: '用于文档分段向量化与语义检索（需包含服务商 /v1 路径）。' },
  { key: 'rerank', label: '重排模型 (Rerank)', desc: '可选配置标准 /rerank 接口，对混合检索结果进行 Cross-Encoder 精排。' },
  { key: 'vlm', label: '视觉与 OCR (VLM)', desc: '默认内置本地离线 RapidOCR；如需高精度版面识别，可配置视觉大模型 API。' },
];

const filteredModels = computed(() => props.models.filter((m) => m.type === activeType.value));
const currentTabInfo = computed(() => tabs.find((t) => t.key === activeType.value)!);

function openCreate() {
  editId.value = '';
  name.value = '';
  baseUrl.value = '';
  modelName.value = '';
  apiKey.value = '';
  dimension.value = 0;
  isDefault.value = filteredModels.value.length === 0;
  errorMsg.value = '';
  testMsg.value = null;
  showForm.value = true;
}

function openEdit(m: ModelConfig) {
  editId.value = m.id;
  name.value = m.name;
  baseUrl.value = m.base_url;
  modelName.value = m.model_name;
  apiKey.value = '';
  dimension.value = m.dimension;
  isDefault.value = m.is_default;
  errorMsg.value = '';
  testMsg.value = null;
  showForm.value = true;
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
        <h3>模型设置中心</h3>
        <button class="icon-btn" @click="emit('close')"><X :size="18" /></button>
      </div>

      <div style="display: flex; gap: 6px; padding: 12px 20px 0; border-bottom: 1px solid var(--border); background: var(--bg-sidebar);">
        <button
          v-for="t in tabs"
          :key="t.key"
          class="btn btn-sm"
          :style="activeType === t.key ? 'border-bottom: 2px solid var(--accent); color: var(--accent); border-radius: 6px 6px 0 0; font-weight: 600;' : 'border-color: transparent; background: transparent;'"
          @click="activeType = t.key; showForm = false; testMsg = null"
        >
          {{ t.label }}
        </button>
      </div>

      <div class="modal-body">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; gap: 12px;">
          <p style="margin: 0; font-size: 12.5px; color: var(--text-secondary);">{{ currentTabInfo.desc }}</p>
          <button class="btn btn-primary btn-sm" @click="openCreate">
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
              <label class="field-label">显示名称</label>
              <input v-model.trim="name" class="input" required placeholder="如：DeepSeek / Qwen" />
            </div>
            <div>
              <label class="field-label">模型 ID（model）</label>
              <input v-model.trim="modelName" class="input" required placeholder="如：deepseek-chat / bge-m3" />
            </div>
            <div style="grid-column: span 2;">
              <label class="field-label">Base URL</label>
              <input v-model.trim="baseUrl" type="url" class="input" required placeholder="例如 https://api.deepseek.com/v1" />
            </div>
            <div>
              <label class="field-label">API Key</label>
              <input v-model="apiKey" type="password" class="input" autocomplete="off" :placeholder="editId ? '留空保留原密钥' : '填写密钥'" />
            </div>
            <div v-if="activeType === 'embedding'">
              <label class="field-label">向量维度（可选，测通自动识别）</label>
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
              <div style="display: flex; align-items: center; gap: 8px;">
                <strong style="font-size: 14px;">{{ m.name }}</strong>
                <span v-if="m.is_default" class="badge badge-accent">默认</span>
                <span v-if="m.dimension" class="badge">{{ m.dimension }} 维</span>
                <span v-if="m.has_key" class="badge badge-green">已填密钥</span>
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
