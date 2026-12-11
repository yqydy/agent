<script setup lang="ts">
import { ref, watch, onMounted } from 'vue';
import { Search, Plus, History, Pencil, Trash2, Check, X } from 'lucide-vue-next';
import { api, type ChunkItem, type DocumentItem } from '../api/client';

const props = defineProps<{
  kbId: string;
  documents: DocumentItem[];
  initialDocId?: string;
}>();

const selectedDocId = ref(props.initialDocId || '');
const searchQ = ref('');
const chunks = ref<ChunkItem[]>([]);
const total = ref(0);
const loading = ref(false);
const editingChunkId = ref('');
const editContent = ref('');
const editSection = ref('');
const editNote = ref('');
const revisionChunk = ref<ChunkItem | null>(null);
const showAddModal = ref(false);
const addContent = ref('');
const addSection = ref('');
const addPage = ref(1);
const busyMsg = ref('');

watch(
  () => props.initialDocId,
  (val) => {
    if (val) selectedDocId.value = val;
  },
);

watch(
  () => props.documents,
  (docs) => {
    if (!selectedDocId.value && docs.length) {
      selectedDocId.value = docs[0].id;
    }
  },
  { immediate: true },
);

async function loadChunks() {
  if (!selectedDocId.value) {
    chunks.value = [];
    total.value = 0;
    return;
  }
  loading.value = true;
  try {
    const params = new URLSearchParams({ page: '1', page_size: '100' });
    if (searchQ.value.trim()) params.set('q', searchQ.value.trim());
    const data = await api<{ total: number; items: ChunkItem[] }>(
      `/api/documents/${selectedDocId.value}/chunks?${params.toString()}`,
    );
    chunks.value = data.items;
    total.value = data.total;
  } finally {
    loading.value = false;
  }
}

watch(selectedDocId, loadChunks);
onMounted(loadChunks);

function startEdit(c: ChunkItem) {
  editingChunkId.value = c.id;
  editContent.value = c.content;
  editSection.value = c.section_title;
  editNote.value = '';
}

async function saveEdit(c: ChunkItem) {
  busyMsg.value = '正在保存并重算向量与全文索引…';
  try {
    await api(`/api/chunks/${c.id}`, {
      method: 'PATCH',
      body: JSON.stringify({
        content: editContent.value,
        section_title: editSection.value,
        note: editNote.value,
      }),
    });
    editingChunkId.value = '';
    await loadChunks();
  } finally {
    busyMsg.value = '';
  }
}

async function toggleEnable(c: ChunkItem) {
  const next = c.enable_status === 'enabled' ? 'disabled' : 'enabled';
  await api(`/api/chunks/${c.id}`, {
    method: 'PATCH',
    body: JSON.stringify({ enable_status: next }),
  });
  await loadChunks();
}

async function removeChunk(c: ChunkItem) {
  if (!confirm(`确认删除第 #${c.chunk_index + 1} 号分段？`)) return;
  await api(`/api/chunks/${c.id}`, { method: 'DELETE' });
  await loadChunks();
}

async function submitAddChunk() {
  if (!selectedDocId.value || !addContent.value.trim()) return;
  busyMsg.value = '正在新增分段并建立索引…';
  try {
    await api(`/api/documents/${selectedDocId.value}/chunks`, {
      method: 'POST',
      body: JSON.stringify({
        content: addContent.value,
        section_title: addSection.value,
        page_no: addPage.value,
      }),
    });
    showAddModal.value = false;
    addContent.value = '';
    addSection.value = '';
    await loadChunks();
  } finally {
    busyMsg.value = '';
  }
}
</script>

<template>
  <div>
    <div style="display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 16px;">
      <select v-model="selectedDocId" class="select" style="max-width: 280px;">
        <option value="" disabled>选择文档</option>
        <option v-for="d in documents" :key="d.id" :value="d.id">
          {{ d.title }} ({{ d.chunk_count }} 段)
        </option>
      </select>

      <div style="position: relative; flex: 1; min-width: 200px; max-width: 320px;">
        <Search :size="14" style="position: absolute; left: 10px; top: 10px; color: var(--text-muted);" />
        <input
          v-model="searchQ"
          class="input"
          style="padding-left: 30px;"
          placeholder="搜索分段内容…"
          @keydown.enter="loadChunks"
        />
      </div>

      <button class="btn" @click="loadChunks">搜索</button>
      <button v-if="selectedDocId" class="btn btn-primary" style="margin-left: auto;" @click="showAddModal = true">
        <Plus :size="14" /> 手工新增分段
      </button>
    </div>

    <p v-if="busyMsg" style="font-size: 12.5px; color: var(--accent); margin-bottom: 10px;">{{ busyMsg }}</p>

    <div v-if="!documents.length" style="text-align: center; padding: 48px; color: var(--text-muted); border: 1px dashed var(--border); border-radius: 12px;">
      请先在「文档管理」上传并解析文档，随后可在此查看、校对和修订每个分段。
    </div>
    <div v-else-if="loading" style="padding: 30px; text-align: center; color: var(--text-muted);">正在加载分段…</div>
    <div v-else-if="!chunks.length" style="padding: 40px; text-align: center; color: var(--text-muted); border: 1px dashed var(--border); border-radius: 12px;">
      暂无符合条件的分段
    </div>

    <div v-else style="display: flex; flex-direction: column; gap: 12px;">
      <div style="font-size: 12px; color: var(--text-muted);">共 {{ total }} 个正文分段</div>
      <div
        v-for="c in chunks"
        :key="c.id"
        style="border: 1px solid var(--border); border-radius: 10px; padding: 14px; background: #fff;"
        :style="c.enable_status === 'disabled' ? 'opacity: 0.6; background: #fafafa;' : ''"
      >
        <div style="display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 8px; flex-wrap: wrap;">
          <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
            <span class="badge badge-accent">#{{ c.chunk_index + 1 }}</span>
            <span v-if="c.page_no" class="badge">第 {{ c.page_no }} 页</span>
            <span v-if="c.section_title" class="badge badge-blue">{{ c.section_title }}</span>
            <span :class="['badge', c.source_type === 'ocr' ? 'badge-amber' : 'badge-green']">
              {{ c.source_type === 'ocr' ? 'OCR 识别' : '文本提取' }}
            </span>
            <span class="badge">{{ c.content.length }} 字</span>
          </div>

          <div style="display: flex; align-items: center; gap: 8px;">
            <label class="switch" :title="c.enable_status === 'enabled' ? '已启用检索' : '已禁用'">
              <input type="checkbox" :checked="c.enable_status === 'enabled'" @change="toggleEnable(c)" />
              <span class="slider"></span>
            </label>
            <button v-if="c.revisions?.length" class="btn btn-sm" @click="revisionChunk = c">
              <History :size="13" /> 修订({{ c.revisions.length }})
            </button>
            <button class="btn btn-sm" @click="startEdit(c)">
              <Pencil :size="13" /> 编辑
            </button>
            <button class="btn btn-sm btn-danger" @click="removeChunk(c)">
              <Trash2 :size="13" />
            </button>
          </div>
        </div>

        <template v-if="editingChunkId === c.id">
          <div style="display: grid; gap: 8px; margin-top: 8px;">
            <input v-model="editSection" class="input" placeholder="章节标题（可选）" />
            <textarea v-model="editContent" rows="5" class="textarea"></textarea>
            <input v-model="editNote" class="input" placeholder="修订备注（可选）" />
            <div style="display: flex; gap: 8px; justify-content: flex-end;">
              <button class="btn btn-sm" @click="editingChunkId = ''"><X :size="13" /> 取消</button>
              <button class="btn btn-primary btn-sm" @click="saveEdit(c)"><Check :size="13" /> 保存并重建索引</button>
            </div>
          </div>
        </template>
        <template v-else>
          <div style="font-size: 13.5px; line-height: 1.68; white-space: pre-wrap; color: var(--text-main);">
            {{ c.content }}
          </div>
          <div
            v-if="c.generated_questions?.length"
            style="margin-top: 10px; padding-top: 8px; border-top: 1px dashed var(--border); font-size: 12px; color: var(--text-secondary);"
          >
            <strong>关联检索问题：</strong>
            <span v-for="(gq, gi) in c.generated_questions" :key="gi" class="badge" style="margin: 2px 4px 2px 0;">
              {{ gq }}
            </span>
          </div>
        </template>
      </div>
    </div>

    <!-- Revision History Modal -->
    <div v-if="revisionChunk" class="modal-overlay" @click.self="revisionChunk = null">
      <div class="modal-card narrow">
        <div class="modal-head">
          <h3>分段 #{{ revisionChunk.chunk_index + 1 }} 修订记录</h3>
          <button class="icon-btn" @click="revisionChunk = null"><X :size="18" /></button>
        </div>
        <div class="modal-body" style="display: flex; flex-direction: column; gap: 12px;">
          <div
            v-for="rv in revisionChunk.revisions"
            :key="rv.id"
            style="border: 1px solid var(--border); border-radius: 8px; padding: 10px; font-size: 12.5px;"
          >
            <div style="color: var(--text-muted); margin-bottom: 6px;">
              {{ new Date(rv.created_at).toLocaleString() }} {{ rv.note ? `· 备注：${rv.note}` : '' }}
            </div>
            <div style="background: #fef2f2; padding: 6px 8px; border-radius: 6px; margin-bottom: 6px;">
              <strong>修改前：</strong>{{ rv.previous_content }}
            </div>
            <div style="background: #f0fdf4; padding: 6px 8px; border-radius: 6px;">
              <strong>修改后：</strong>{{ rv.new_content }}
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- Add Chunk Modal -->
    <div v-if="showAddModal" class="modal-overlay" @click.self="showAddModal = false">
      <div class="modal-card narrow">
        <div class="modal-head">
          <h3>手工新增分段</h3>
          <button class="icon-btn" @click="showAddModal = false"><X :size="18" /></button>
        </div>
        <div class="modal-body" style="display: grid; gap: 12px;">
          <div>
            <label class="field-label">章节标题（可选）</label>
            <input v-model="addSection" class="input" placeholder="如：第三章 预备党员的接收" />
          </div>
          <div>
            <label class="field-label">页码（可选）</label>
            <input v-model.number="addPage" type="number" min="0" class="input" />
          </div>
          <div>
            <label class="field-label">分段内容</label>
            <textarea v-model="addContent" rows="6" class="textarea" placeholder="输入分段正文…"></textarea>
          </div>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="showAddModal = false">取消</button>
          <button class="btn btn-primary" :disabled="!addContent.trim()" @click="submitAddChunk">保存并索引</button>
        </div>
      </div>
    </div>
  </div>
</template>
