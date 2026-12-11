<script setup lang="ts">
import { ref, onMounted, watch } from 'vue';
import { Trash2, ZoomIn, X, RefreshCw } from 'lucide-vue-next';
import { api, type ChunkImageItem, type DocumentItem } from '../api/client';

const props = defineProps<{
  kbId: string;
  documents: DocumentItem[];
}>();

const images = ref<ChunkImageItem[]>([]);
const filterDocId = ref('');
const loading = ref(false);
const previewImage = ref<ChunkImageItem | null>(null);

async function loadImages() {
  loading.value = true;
  try {
    const qs = filterDocId.value ? `?doc_id=${encodeURIComponent(filterDocId.value)}` : '';
    images.value = await api<ChunkImageItem[]>(`/api/kbs/${props.kbId}/images${qs}`);
  } finally {
    loading.value = false;
  }
}

onMounted(loadImages);
watch(() => props.kbId, loadImages);

async function removeImage(img: ChunkImageItem) {
  if (!confirm('确认删除该提取图片？')) return;
  await api(`/api/images/${img.id}`, { method: 'DELETE' });
  await loadImages();
}
</script>

<template>
  <div>
    <div style="display: flex; gap: 10px; align-items: center; margin-bottom: 16px;">
      <select v-model="filterDocId" class="select" style="max-width: 280px;" @change="loadImages">
        <option value="">全部文档图片</option>
        <option v-for="d in documents" :key="d.id" :value="d.id">{{ d.title }}</option>
      </select>
      <button class="btn btn-sm" @click="loadImages"><RefreshCw :size="13" /> 刷新</button>
      <span style="font-size: 12.5px; color: var(--text-muted); margin-left: auto;">共 {{ images.length }} 张图片</span>
    </div>

    <div v-if="loading" style="padding: 36px; text-align: center; color: var(--text-muted);">加载中…</div>
    <div v-else-if="!images.length" style="text-align: center; padding: 54px; border: 1px dashed var(--border); border-radius: 12px; color: var(--text-muted); font-size: 13px;">
      暂无提取图片。上传含插图的 PDF / DOCX / PPTX 或直接上传图片后，将在此集中展示与查看 OCR 文本。
    </div>

    <div v-else style="display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 14px;">
      <div
        v-for="img in images"
        :key="img.id"
        style="border: 1px solid var(--border); border-radius: 10px; overflow: hidden; background: #fff; display: flex; flex-direction: column;"
      >
        <div
          style="height: 150px; background: #f8fafc; display: grid; place-items: center; overflow: hidden; cursor: pointer; position: relative;"
          @click="previewImage = img"
        >
          <img :src="img.url" :alt="img.doc_title" style="max-width: 100%; max-height: 150px; object-fit: contain;" />
          <span class="badge" style="position: absolute; top: 8px; left: 8px; background: rgba(255,255,255,0.9);">
            P{{ img.page_no }} · {{ img.width }}×{{ img.height }}
          </span>
        </div>
        <div style="padding: 10px 12px; flex: 1; display: flex; flex-direction: column; gap: 6px;">
          <div style="font-size: 12.5px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">
            {{ img.doc_title }}
          </div>
          <div style="font-size: 11.5px; color: var(--text-secondary); line-height: 1.5; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; flex: 1;">
            {{ img.ocr_text || img.caption || '（未识别到文字）' }}
          </div>
          <div style="display: flex; justify-content: flex-end; gap: 6px; padding-top: 4px;">
            <button class="btn btn-sm" @click="previewImage = img"><ZoomIn :size="12" /> 查看</button>
            <button class="btn btn-sm btn-danger" @click="removeImage(img)"><Trash2 :size="12" /></button>
          </div>
        </div>
      </div>
    </div>

    <div v-if="previewImage" class="modal-overlay" @click.self="previewImage = null">
      <div class="modal-card">
        <div class="modal-head">
          <h3>{{ previewImage.doc_title }} · 第 {{ previewImage.page_no }} 页</h3>
          <button class="icon-btn" @click="previewImage = null"><X :size="18" /></button>
        </div>
        <div class="modal-body" style="display: grid; gap: 14px;">
          <div style="text-align: center; background: #f8fafc; padding: 12px; border-radius: 8px;">
            <img :src="previewImage.url" style="max-width: 100%; max-height: 420px; object-fit: contain;" />
          </div>
          <div>
            <strong style="font-size: 13px; display: block; margin-bottom: 6px;">OCR 识别文本</strong>
            <div style="padding: 10px 12px; border: 1px solid var(--border); border-radius: 8px; background: #fafafa; font-size: 13px; white-space: pre-wrap; max-height: 180px; overflow-y: auto;">
              {{ previewImage.ocr_text || '未识别到文字' }}
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
