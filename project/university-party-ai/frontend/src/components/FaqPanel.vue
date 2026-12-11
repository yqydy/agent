<script setup lang="ts">
import { ref, onMounted } from 'vue';
import { Plus, Upload, Download, Search, Pencil, Trash2, X } from 'lucide-vue-next';
import { api, type FaqItem } from '../api/client';

const props = defineProps<{
  kbId: string;
}>();

const emit = defineEmits<{
  (e: 'changed'): void;
}>();

const items = ref<FaqItem[]>([]);
const searchQ = ref('');
const loading = ref(false);
const showModal = ref(false);
const editId = ref('');
const question = ref('');
const similarText = ref('');
const answer = ref('');
const importing = ref(false);
const statusMsg = ref('');
const fileInput = ref<HTMLInputElement | null>(null);

async function loadFaq() {
  loading.value = true;
  try {
    const qs = searchQ.value.trim() ? `?q=${encodeURIComponent(searchQ.value.trim())}` : '';
    items.value = await api<FaqItem[]>(`/api/kbs/${props.kbId}/faq${qs}`);
  } finally {
    loading.value = false;
  }
}

onMounted(loadFaq);

function openCreate() {
  editId.value = '';
  question.value = '';
  similarText.value = '';
  answer.value = '';
  showModal.value = true;
}

function openEdit(item: FaqItem) {
  editId.value = item.id;
  question.value = item.question;
  similarText.value = item.similar_questions.join('\n');
  answer.value = item.answer;
  showModal.value = true;
}

async function saveFaq() {
  const sims = similarText.value
    .split(/\r?\n/)
    .map((s) => s.trim())
    .filter(Boolean);
  if (editId.value) {
    await api(`/api/faq/${editId.value}`, {
      method: 'PATCH',
      body: JSON.stringify({ question: question.value, similar_questions: sims, answer: answer.value }),
    });
  } else {
    await api(`/api/kbs/${props.kbId}/faq`, {
      method: 'POST',
      body: JSON.stringify({ question: question.value, similar_questions: sims, answer: answer.value }),
    });
  }
  showModal.value = false;
  await loadFaq();
  emit('changed');
}

async function toggleEnable(item: FaqItem) {
  const next = item.enable_status === 'enabled' ? 'disabled' : 'enabled';
  await api(`/api/faq/${item.id}`, {
    method: 'PATCH',
    body: JSON.stringify({ enable_status: next }),
  });
  await loadFaq();
}

async function removeFaq(item: FaqItem) {
  if (!confirm(`确认删除问答“${item.question}”？`)) return;
  await api(`/api/faq/${item.id}`, { method: 'DELETE' });
  await loadFaq();
  emit('changed');
}

async function handleImport(e: Event) {
  const input = e.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  importing.value = true;
  statusMsg.value = '';
  try {
    const fd = new FormData();
    fd.append('file', file);
    const res = await api<{ imported: number }>(`/api/kbs/${props.kbId}/faq/import`, {
      method: 'POST',
      body: fd,
    });
    statusMsg.value = `成功导入 ${res.imported} 条 FAQ 问答并完成索引。`;
    await loadFaq();
    emit('changed');
  } catch (err) {
    statusMsg.value = `导入失败：${(err as Error).message}`;
  } finally {
    importing.value = false;
    input.value = '';
  }
}
</script>

<template>
  <div>
    <div style="display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 14px;">
      <div style="position: relative; flex: 1; min-width: 220px; max-width: 340px;">
        <Search :size="14" style="position: absolute; left: 10px; top: 10px; color: var(--text-muted);" />
        <input v-model="searchQ" class="input" style="padding-left: 30px;" placeholder="搜索标准问或答案…" @keydown.enter="loadFaq" />
      </div>
      <button class="btn" @click="loadFaq">搜索</button>

      <div style="margin-left: auto; display: flex; gap: 8px; flex-wrap: wrap;">
        <input ref="fileInput" type="file" accept=".json,.csv,.xlsx" hidden @change="handleImport" />
        <button class="btn" :disabled="importing" @click="fileInput?.click()">
          <Upload :size="14" /> {{ importing ? '导入中…' : '批量导入 (CSV/XLSX/JSON)' }}
        </button>
        <a class="btn" :href="`/api/kbs/${kbId}/faq/export`" style="text-decoration: none;">
          <Download :size="14" /> 导出 JSON
        </a>
        <button class="btn btn-primary" @click="openCreate">
          <Plus :size="14" /> 新增问答
        </button>
      </div>
    </div>

    <p v-if="statusMsg" style="font-size: 12.5px; color: var(--accent); margin-bottom: 10px;">{{ statusMsg }}</p>

    <div v-if="loading" style="padding: 30px; text-align: center; color: var(--text-muted);">加载中…</div>
    <div v-else-if="!items.length" style="text-align: center; padding: 50px; border: 1px dashed var(--border); border-radius: 12px; color: var(--text-muted);">
      暂无 FAQ 问答条目，点击右上角「新增问答」或「批量导入」。
    </div>

    <div v-else style="display: flex; flex-direction: column; gap: 10px;">
      <div
        v-for="item in items"
        :key="item.id"
        style="border: 1px solid var(--border); border-radius: 10px; padding: 14px; background: #fff;"
        :style="item.enable_status === 'disabled' ? 'opacity: 0.6;' : ''"
      >
        <div style="display: flex; justify-content: space-between; align-items: start; gap: 12px;">
          <div style="flex: 1;">
            <div style="font-weight: 600; font-size: 14px; margin-bottom: 6px;">Q：{{ item.question }}</div>
            <div v-if="item.similar_questions.length" style="display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 8px;">
              <span v-for="(sq, i) in item.similar_questions" :key="i" class="badge">相似问：{{ sq }}</span>
            </div>
            <div style="font-size: 13.5px; color: var(--text-secondary); line-height: 1.65; white-space: pre-wrap;">
              A：{{ item.answer }}
            </div>
          </div>
          <div style="display: flex; align-items: center; gap: 8px; flex-shrink: 0;">
            <label class="switch">
              <input type="checkbox" :checked="item.enable_status === 'enabled'" @change="toggleEnable(item)" />
              <span class="slider"></span>
            </label>
            <button class="btn btn-sm" @click="openEdit(item)"><Pencil :size="13" /></button>
            <button class="btn btn-sm btn-danger" @click="removeFaq(item)"><Trash2 :size="13" /></button>
          </div>
        </div>
      </div>
    </div>

    <div v-if="showModal" class="modal-overlay" @click.self="showModal = false">
      <div class="modal-card narrow">
        <div class="modal-head">
          <h3>{{ editId ? '编辑问答条目' : '新增问答条目' }}</h3>
          <button class="icon-btn" @click="showModal = false"><X :size="18" /></button>
        </div>
        <form class="modal-body" style="display: grid; gap: 12px;" @submit.prevent="saveFaq">
          <div>
            <label class="field-label">标准问题</label>
            <input v-model="question" class="input" required placeholder="例如：入党申请人递交入党申请书后多久可以确定为入党积极分子？" />
          </div>
          <div>
            <label class="field-label">相似问法（每行一条，可选）</label>
            <textarea v-model="similarText" rows="3" class="textarea" placeholder="递交申请书后什么时候成为积极分子&#10;入党积极分子确定条件和时间"></textarea>
          </div>
          <div>
            <label class="field-label">标准答案</label>
            <textarea v-model="answer" rows="5" class="textarea" required placeholder="输入准确、完整的标准解答…"></textarea>
          </div>
          <div class="modal-foot" style="padding: 12px 0 0; border-top: 1px solid var(--border);">
            <button type="button" class="btn" @click="showModal = false">取消</button>
            <button type="submit" class="btn btn-primary">保存并建立索引</button>
          </div>
        </form>
      </div>
    </div>
  </div>
</template>
