<script setup lang="ts">
import { ref, computed, onMounted, watch } from 'vue';
import {
  FolderPlus,
  FilePlus,
  Sparkles,
  Network,
  ShieldAlert,
  BookOpen,
  History,
  Link2,
  Pin,
  Trash2,
  RotateCcw,
  Check,
  X,
  Save,
} from 'lucide-vue-next';
import {
  api,
  type DocumentItem,
  type GraphEdge,
  type GraphNode,
  type WikiFolder,
  type WikiIssue,
  type WikiPageDetail,
  type WikiPageSummary,
  type WikiRevision,
} from '../api/client';
import { renderMarkdown } from '../utils/markdown';
import ForceGraph from './ForceGraph.vue';

const props = defineProps<{
  kbId: string;
  documents: DocumentItem[];
}>();

const emit = defineEmits<{
  (e: 'changed'): void;
}>();

const subView = ref<'pages' | 'graph' | 'issues'>('pages');
const folders = ref<WikiFolder[]>([]);
const pages = ref<WikiPageSummary[]>([]);
const selectedFolderId = ref<string>('__all__');
const searchQ = ref('');
const activePage = ref<WikiPageDetail | null>(null);
const editMode = ref<'preview' | 'edit' | 'split'>('preview');

// Editor fields
const editTitle = ref('');
const editFolderId = ref('');
const editContent = ref('');
const editSummary = ref('');
const editNote = ref('');
const saving = ref(false);

// Right inspector tab
const inspectorTab = ref<'links' | 'revisions'>('links');
const revisions = ref<WikiRevision[]>([]);
const activeDiffRev = ref<WikiRevision | null>(null);

// Graph & Issues
const graphNodes = ref<GraphNode[]>([]);
const graphEdges = ref<GraphEdge[]>([]);
const issues = ref<WikiIssue[]>([]);
const scanning = ref(false);

// Modals
const showNewFolder = ref(false);
const newFolderName = ref('');
const showNewPage = ref(false);
const newPageTitle = ref('');
const showCompile = ref(false);
const compileDocIds = ref<string[]>([]);
const compileFolderId = ref('');
const compilePrompt = ref('');
const compiling = ref(false);
const statusMsg = ref('');

const completedDocs = computed(() => props.documents.filter((d) => d.parse_status === 'completed'));

const filteredPages = computed(() => {
  const q = searchQ.value.trim().toLowerCase();
  return pages.value.filter((p) => {
    if (selectedFolderId.value !== '__all__' && p.folder_id !== selectedFolderId.value) return false;
    if (q && !p.title.toLowerCase().includes(q) && !p.summary.toLowerCase().includes(q)) return false;
    return true;
  });
});

async function loadWikiBase() {
  const [fRes, pRes] = await Promise.all([
    api<WikiFolder[]>(`/api/kbs/${props.kbId}/wiki/folders`),
    api<WikiPageSummary[]>(`/api/kbs/${props.kbId}/wiki/pages`),
  ]);
  folders.value = fRes;
  pages.value = pRes;
  if (!activePage.value && pRes.length) {
    await openPage(pRes[0].id);
  }
}

async function openPage(pageId: string) {
  const detail = await api<WikiPageDetail>(`/api/wiki/pages/${pageId}`);
  activePage.value = detail;
  editTitle.value = detail.title;
  editFolderId.value = detail.folder_id;
  editContent.value = detail.content;
  editSummary.value = detail.summary;
  editNote.value = '';
  subView.value = 'pages';
  revisions.value = await api<WikiRevision[]>(`/api/wiki/pages/${pageId}/revisions`);
}

onMounted(loadWikiBase);
watch(() => props.kbId, () => {
  activePage.value = null;
  loadWikiBase();
});

async function createFolder() {
  if (!newFolderName.value.trim()) return;
  await api(`/api/kbs/${props.kbId}/wiki/folders`, {
    method: 'POST',
    body: JSON.stringify({ name: newFolderName.value.trim(), parent_id: '' }),
  });
  newFolderName.value = '';
  showNewFolder.value = false;
  await loadWikiBase();
}

async function deleteFolder(fid: string) {
  if (!confirm('删除目录不会删除页面（页面将移至未分组），确认？')) return;
  await api(`/api/wiki/folders/${fid}`, { method: 'DELETE' });
  if (selectedFolderId.value === fid) selectedFolderId.value = '__all__';
  await loadWikiBase();
}

async function createPage() {
  if (!newPageTitle.value.trim()) return;
  const folder = selectedFolderId.value === '__all__' ? '' : selectedFolderId.value;
  const created = await api<WikiPageDetail>(`/api/kbs/${props.kbId}/wiki/pages`, {
    method: 'POST',
    body: JSON.stringify({
      title: newPageTitle.value.trim(),
      folder_id: folder,
      content: `# ${newPageTitle.value.trim()}\n\n在此编写词条内容，可使用 [[其他页面标题]] 建立双链。\n`,
    }),
  });
  newPageTitle.value = '';
  showNewPage.value = false;
  await loadWikiBase();
  await openPage(created.id);
  editMode.value = 'edit';
  emit('changed');
}

async function savePage() {
  if (!activePage.value) return;
  saving.value = true;
  statusMsg.value = '';
  try {
    const updated = await api<WikiPageDetail>(`/api/wiki/pages/${activePage.value.id}`, {
      method: 'PATCH',
      body: JSON.stringify({
        title: editTitle.value,
        folder_id: editFolderId.value,
        content: editContent.value,
        summary: editSummary.value,
        note: editNote.value || '人工编辑',
      }),
    });
    activePage.value = updated;
    editNote.value = '';
    statusMsg.value = 'Wiki 页面已保存并同步全文与向量索引。';
    await loadWikiBase();
    revisions.value = await api<WikiRevision[]>(`/api/wiki/pages/${updated.id}/revisions`);
    emit('changed');
  } finally {
    saving.value = false;
  }
}

async function togglePinPage(p: WikiPageDetail) {
  await api(`/api/wiki/pages/${p.id}`, {
    method: 'PATCH',
    body: JSON.stringify({ is_pinned: !p.is_pinned }),
  });
  await loadWikiBase();
  await openPage(p.id);
}

async function removePage(p: WikiPageDetail) {
  if (!confirm(`确认删除 Wiki 页面《${p.title}》？`)) return;
  await api(`/api/wiki/pages/${p.id}`, { method: 'DELETE' });
  activePage.value = null;
  await loadWikiBase();
  emit('changed');
}

async function rollbackTo(rev: WikiRevision) {
  if (!activePage.value || !confirm(`确定将当前页面回滚到版本 v${rev.version}？`)) return;
  const res = await api<WikiPageDetail>(`/api/wiki/pages/${activePage.value.id}/rollback`, {
    method: 'POST',
    body: JSON.stringify({ revision_id: rev.id }),
  });
  statusMsg.value = `已回滚至版本 v${rev.version}。`;
  await openPage(res.id);
  await loadWikiBase();
}

function insertWikilink(title: string) {
  editContent.value += ` [[${title}]] `;
}

function renderWikiHtml(text: string): string {
  const html = renderMarkdown(text);
  return html.replace(
    /\[\[([^\]|]+?)(?:\|([^\]]+?))?\]\]/g,
    (_m, target: string, alias?: string) =>
      `<button type="button" class="cite-pill" data-wikilink="${target.trim()}">${alias ? alias.trim() : target.trim()}</button>`,
  );
}

async function onPreviewClick(e: MouseEvent) {
  const target = e.target as HTMLElement | null;
  const btn = target?.closest('[data-wikilink]') as HTMLElement | null;
  if (!btn) return;
  const label = (btn.dataset.wikilink || '').trim();
  if (!label) return;
  const match = pages.value.find(
    (p) => p.title.toLowerCase() === label.toLowerCase() || p.slug.toLowerCase() === label.toLowerCase(),
  );
  if (match) {
    await openPage(match.id);
  } else if (confirm(`词条《${label}》尚未创建，是否立即创建？`)) {
    const created = await api<WikiPageDetail>(`/api/kbs/${props.kbId}/wiki/pages`, {
      method: 'POST',
      body: JSON.stringify({
        title: label,
        folder_id: activePage.value?.folder_id || '',
        content: `# ${label}\n\n待补充内容。\n`,
      }),
    });
    await loadWikiBase();
    await openPage(created.id);
    editMode.value = 'edit';
  }
}

async function openGraphView() {
  subView.value = 'graph';
  const res = await api<{ nodes: GraphNode[]; edges: GraphEdge[] }>(`/api/kbs/${props.kbId}/wiki/graph`);
  graphNodes.value = res.nodes;
  graphEdges.value = res.edges;
}

async function openIssuesView() {
  subView.value = 'issues';
  issues.value = await api<WikiIssue[]>(`/api/kbs/${props.kbId}/wiki/issues`);
}

async function scanIssues() {
  scanning.value = true;
  try {
    issues.value = await api<WikiIssue[]>(`/api/kbs/${props.kbId}/wiki/issues/scan`, { method: 'POST' });
  } finally {
    scanning.value = false;
  }
}

async function fixIssue(issue: WikiIssue, action: 'create_target' | 'remove_link' | 'dismiss') {
  await api(`/api/wiki/issues/${issue.id}/fix`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  });
  await scanIssues();
  await loadWikiBase();
  emit('changed');
}

async function runCompile() {
  if (!compileDocIds.value.length) return;
  compiling.value = true;
  statusMsg.value = '';
  try {
    const created = await api<WikiPageDetail>(`/api/kbs/${props.kbId}/wiki/compile`, {
      method: 'POST',
      body: JSON.stringify({
        doc_ids: compileDocIds.value,
        folder_id: compileFolderId.value,
        custom_prompt: compilePrompt.value,
      }),
    });
    showCompile.value = false;
    compileDocIds.value = [];
    compilePrompt.value = '';
    statusMsg.value = `AI 已成功编译生成 Wiki 页面《${created.title}》。`;
    await loadWikiBase();
    await openPage(created.id);
    emit('changed');
  } catch (e) {
    statusMsg.value = `编译失败：${(e as Error).message}`;
  } finally {
    compiling.value = false;
  }
}
</script>

<template>
  <div>
    <!-- Sub-view Header -->
    <div style="display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 14px;">
      <button :class="['btn btn-sm', { 'btn-primary': subView === 'pages' }]" @click="subView = 'pages'">
        <BookOpen :size="14" /> Wiki 页面 ({{ pages.length }})
      </button>
      <button :class="['btn btn-sm', { 'btn-primary': subView === 'graph' }]" @click="openGraphView">
        <Network :size="14" /> Wiki 关系图
      </button>
      <button :class="['btn btn-sm', { 'btn-primary': subView === 'issues' }]" @click="openIssuesView">
        <ShieldAlert :size="14" /> 健康巡检
      </button>

      <div style="margin-left: auto; display: flex; gap: 8px; flex-wrap: wrap;">
        <button class="btn btn-sm" @click="showNewFolder = true"><FolderPlus :size="14" /> 新建目录</button>
        <button class="btn btn-sm" @click="showNewPage = true"><FilePlus :size="14" /> 新建页面</button>
        <button
          id="compileWikiBtn"
          class="btn btn-primary btn-sm"
          :disabled="!completedDocs.length"
          @click="compileDocIds = completedDocs.slice(0, 1).map((d) => d.id); showCompile = true"
        >
          <Sparkles :size="14" /> AI 编译文档到 Wiki
        </button>
      </div>
    </div>

    <p v-if="statusMsg" style="font-size: 12.5px; color: var(--accent); margin-bottom: 10px;">{{ statusMsg }}</p>

    <!-- Sub-view 1: Pages 3-Column Workspace -->
    <div v-if="subView === 'pages'" style="display: grid; grid-template-columns: 230px 1fr 270px; gap: 14px; align-items: start;">
      <!-- Left: Folders & Page Tree -->
      <div style="border: 1px solid var(--border); border-radius: 12px; padding: 12px; background: #fafafa; min-height: 540px; max-height: 620px; overflow-y: auto;">
        <input v-model="searchQ" class="input" style="margin-bottom: 10px; font-size: 12.5px;" placeholder="搜索 Wiki 页面…" />

        <div style="font-size: 11px; color: var(--text-muted); margin-bottom: 4px;">目录筛选</div>
        <button
          class="nav-item"
          :class="{ active: selectedFolderId === '__all__' }"
          style="padding: 6px 8px; font-size: 12.5px;"
          @click="selectedFolderId = '__all__'"
        >
          全部页面 ({{ pages.length }})
        </button>
        <button
          class="nav-item"
          :class="{ active: selectedFolderId === '' }"
          style="padding: 6px 8px; font-size: 12.5px;"
          @click="selectedFolderId = ''"
        >
          未分组
        </button>
        <div v-for="f in folders" :key="f.id" style="display: flex; align-items: center; gap: 4px;">
          <button
            class="nav-item"
            :class="{ active: selectedFolderId === f.id }"
            style="padding: 6px 8px; font-size: 12.5px; flex: 1;"
            @click="selectedFolderId = f.id"
          >
            📁 {{ f.name }}
          </button>
          <button class="mini-icon-btn" @click="deleteFolder(f.id)"><Trash2 :size="12" /></button>
        </div>

        <div style="font-size: 11px; color: var(--text-muted); margin: 12px 0 6px;">页面列表</div>
        <div v-if="!filteredPages.length" style="font-size: 12px; color: var(--text-muted); padding: 8px;">暂无页面</div>
        <button
          v-for="p in filteredPages"
          :key="p.id"
          class="nav-item"
          :class="{ active: activePage?.id === p.id }"
          style="padding: 7px 8px; font-size: 13px; margin-bottom: 2px;"
          @click="openPage(p.id)"
        >
          <Pin v-if="p.is_pinned" :size="12" style="color: var(--accent); flex-shrink: 0;" />
          <span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">{{ p.title }}</span>
        </button>
      </div>

      <!-- Center: Page Viewer / Editor -->
      <div style="border: 1px solid var(--border); border-radius: 12px; padding: 16px; background: #fff; min-height: 540px;">
        <template v-if="activePage">
          <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding-bottom: 12px; border-bottom: 1px solid var(--border-soft); margin-bottom: 12px;">
            <input v-if="editMode !== 'preview'" v-model="editTitle" class="input" style="font-weight: 700; font-size: 16px; flex: 1;" />
            <h3 v-else style="margin: 0; font-size: 18px; flex: 1;">{{ activePage.title }}</h3>

            <button :class="['btn btn-sm', { 'btn-primary': editMode === 'preview' }]" @click="editMode = 'preview'">预览</button>
            <button :class="['btn btn-sm', { 'btn-primary': editMode === 'edit' }]" @click="editMode = 'edit'">编辑</button>
            <button :class="['btn btn-sm', { 'btn-primary': editMode === 'split' }]" @click="editMode = 'split'">分栏</button>
            <button class="btn btn-sm" title="置顶" @click="togglePinPage(activePage)"><Pin :size="13" /></button>
            <button class="btn btn-sm btn-danger" @click="removePage(activePage)"><Trash2 :size="13" /></button>
          </div>

          <div v-if="editMode !== 'preview'" style="display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; align-items: center;">
            <select v-model="editFolderId" class="select" style="max-width: 170px;">
              <option value="">未分组</option>
              <option v-for="f in folders" :key="f.id" :value="f.id">{{ f.name }}</option>
            </select>
            <input v-model="editSummary" class="input" style="flex: 1; min-width: 160px;" placeholder="一句话摘要（可选）" />
            <select
              class="select"
              style="max-width: 150px;"
              @change="const v = ($event.target as HTMLSelectElement).value; if (v) { insertWikilink(v); ($event.target as HTMLSelectElement).value = ''; }"
            >
              <option value="">+ 插入 [[双链]]</option>
              <option v-for="p in pages.filter((x) => x.id !== activePage?.id)" :key="p.id" :value="p.title">
                [[{{ p.title }}]]
              </option>
            </select>
          </div>

          <div :style="editMode === 'split' ? 'display:grid;grid-template-columns:1fr 1fr;gap:12px;' : ''">
            <textarea
              v-if="editMode !== 'preview'"
              v-model="editContent"
              rows="16"
              class="textarea"
              style="font-family: ui-monospace, Consolas, monospace; font-size: 13px; line-height: 1.6;"
            ></textarea>
            <div
              v-if="editMode !== 'edit'"
              class="md-body"
              style="min-height: 360px; max-height: 460px; overflow-y: auto; padding: 6px 4px;"
              @click="onPreviewClick"
              v-html="renderWikiHtml(editMode === 'split' ? editContent : activePage.content)"
            />
          </div>

          <div v-if="editMode !== 'preview'" style="display: flex; gap: 8px; margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--border-soft);">
            <input v-model="editNote" class="input" placeholder="修订说明（可选）" />
            <button class="btn btn-primary" :disabled="saving" @click="savePage" style="white-space: nowrap;">
              <Save :size="14" /> {{ saving ? '保存中…' : '保存版本' }}
            </button>
          </div>
        </template>
        <div v-else style="height: 480px; display: grid; place-items: center; color: var(--text-muted); font-size: 13px; text-align: center;">
          选择左侧 Wiki 页面查看或编辑，<br />也可点击右上角「AI 编译文档到 Wiki」自动生成结构化词条。
        </div>
      </div>

      <!-- Right: Links, Backlinks & Revisions -->
      <div style="border: 1px solid var(--border); border-radius: 12px; padding: 12px; background: #fff; min-height: 540px; max-height: 620px; overflow-y: auto;">
        <div style="display: flex; gap: 6px; margin-bottom: 12px;">
          <button :class="['btn btn-sm', { 'btn-primary': inspectorTab === 'links' }]" style="flex: 1;" @click="inspectorTab = 'links'">
            <Link2 :size="13" /> 双链关联
          </button>
          <button :class="['btn btn-sm', { 'btn-primary': inspectorTab === 'revisions' }]" style="flex: 1;" @click="inspectorTab = 'revisions'">
            <History :size="13" /> 修订 ({{ revisions.length }})
          </button>
        </div>

        <template v-if="!activePage">
          <div style="font-size: 12.5px; color: var(--text-muted); padding: 16px 6px;">暂无选中页面</div>
        </template>
        <template v-else-if="inspectorTab === 'links'">
          <div style="font-size: 12px; font-weight: 600; margin-bottom: 6px;">出链引用 ({{ activePage.outlink_targets.length }})</div>
          <div v-if="!activePage.outlink_targets.length" style="font-size: 12px; color: var(--text-muted); margin-bottom: 14px;">无出链</div>
          <div v-else style="display: flex; flex-direction: column; gap: 4px; margin-bottom: 14px;">
            <button
              v-for="ol in activePage.outlink_targets"
              :key="ol.label"
              class="btn btn-sm"
              style="justify-content: space-between;"
              @click="ol.target ? openPage(ol.target.id) : null"
            >
              <span>[[{{ ol.label }}]]</span>
              <span :class="['badge', ol.broken ? 'badge-red' : 'badge-green']">{{ ol.broken ? '断链' : '有效' }}</span>
            </button>
          </div>

          <div style="font-size: 12px; font-weight: 600; margin-bottom: 6px;">反向链接 Backlinks ({{ activePage.backlinks.length }})</div>
          <div v-if="!activePage.backlinks.length" style="font-size: 12px; color: var(--text-muted); margin-bottom: 14px;">暂无页面引用此页</div>
          <div v-else style="display: flex; flex-direction: column; gap: 4px; margin-bottom: 14px;">
            <button
              v-for="bl in activePage.backlinks"
              :key="bl.id"
              class="btn btn-sm"
              style="justify-content: flex-start;"
              @click="openPage(bl.id)"
            >
              ← {{ bl.title }}
            </button>
          </div>

          <div v-if="activePage.source_doc_ids.length" style="font-size: 12px; font-weight: 600; margin-bottom: 6px;">
            关联来源文档 ({{ activePage.source_doc_ids.length }})
          </div>
          <div v-for="did in activePage.source_doc_ids" :key="did" class="badge" style="margin: 2px 4px 2px 0;">
            {{ documents.find((d) => d.id === did)?.title || '已删除文档' }}
          </div>
        </template>

        <template v-else>
          <div style="display: flex; flex-direction: column; gap: 8px;">
            <div
              v-for="rv in revisions"
              :key="rv.id"
              style="border: 1px solid var(--border-soft); border-radius: 8px; padding: 8px 10px; font-size: 12px;"
            >
              <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px;">
                <strong>v{{ rv.version }}</strong>
                <span class="badge">{{ rv.source === 'ai_ingest' ? 'AI编译' : rv.source === 'rollback' ? '回滚' : '人工' }}</span>
              </div>
              <div style="color: var(--text-muted); font-size: 11px;">{{ new Date(rv.created_at).toLocaleString() }}</div>
              <div v-if="rv.note" style="color: var(--text-secondary); margin-top: 3px;">{{ rv.note }}</div>
              <div style="display: flex; gap: 6px; margin-top: 6px;">
                <button class="btn btn-sm" @click="activeDiffRev = rv">查看 Diff</button>
                <button class="btn btn-sm" @click="rollbackTo(rv)"><RotateCcw :size="12" /> 回滚</button>
              </div>
            </div>
          </div>
        </template>
      </div>
    </div>

    <!-- Sub-view 2: Wiki Graph -->
    <div v-else-if="subView === 'graph'">
      <ForceGraph
        :nodes="graphNodes"
        :edges="graphEdges"
        :selected-id="activePage?.id"
        @select-node="(n) => openPage(n.id)"
      />
    </div>

    <!-- Sub-view 3: Wiki Issues Health Check -->
    <div v-else-if="subView === 'issues'">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px;">
        <span style="font-size: 13px; color: var(--text-secondary);">
          自动巡检断链（目标不存在的 <code>[[双链]]</code>）、孤立页面、过短页面以及来源文档更新漂移。
        </span>
        <button class="btn btn-primary btn-sm" :disabled="scanning" @click="scanIssues">
          <ShieldAlert :size="14" /> {{ scanning ? '巡检中…' : '立即扫描巡检' }}
        </button>
      </div>

      <div v-if="!issues.length" style="text-align: center; padding: 48px; border: 1px dashed var(--border); border-radius: 12px; color: var(--text-muted); font-size: 13px;">
        未发现健康问题（点击右上角「立即扫描巡检」刷新检测结果）。
      </div>
      <div v-else style="display: flex; flex-direction: column; gap: 10px;">
        <div
          v-for="iss in issues"
          :key="iss.id"
          style="border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap;"
        >
          <div>
            <div style="display: flex; align-items: center; gap: 8px; margin-bottom: 4px;">
              <span :class="['badge', iss.status === 'resolved' ? 'badge-green' : 'badge-amber']">
                {{ iss.issue_type }}
              </span>
              <strong>{{ iss.page_title }}</strong>
            </div>
            <div style="font-size: 13px; color: var(--text-secondary);">{{ iss.detail }}</div>
          </div>
          <div style="display: flex; gap: 6px;" v-if="iss.status === 'open'">
            <button class="btn btn-sm" @click="openPage(iss.page_id)">打开页面</button>
            <button v-if="iss.issue_type === 'broken_link'" class="btn btn-primary btn-sm" @click="fixIssue(iss, 'create_target')">
              自动建页补全
            </button>
            <button v-if="iss.issue_type === 'broken_link'" class="btn btn-sm" @click="fixIssue(iss, 'remove_link')">
              移除失效双链
            </button>
            <button class="btn btn-sm" @click="fixIssue(iss, 'dismiss')"><Check :size="12" /> 忽略</button>
          </div>
        </div>
      </div>
    </div>

    <!-- Diff Modal -->
    <div v-if="activeDiffRev" class="modal-overlay" @click.self="activeDiffRev = null">
      <div class="modal-card">
        <div class="modal-head">
          <h3>版本 v{{ activeDiffRev.version }} 变更对比</h3>
          <button class="icon-btn" @click="activeDiffRev = null"><X :size="18" /></button>
        </div>
        <div class="modal-body">
          <pre style="background: #f8fafc; border: 1px solid var(--border); border-radius: 8px; padding: 12px; font-size: 12px; overflow-x: auto; white-space: pre-wrap;">{{ activeDiffRev.diff || activeDiffRev.content }}</pre>
        </div>
      </div>
    </div>

    <!-- New Folder Modal -->
    <div v-if="showNewFolder" class="modal-overlay" @click.self="showNewFolder = false">
      <div class="modal-card narrow">
        <div class="modal-head">
          <h3>新建 Wiki 目录</h3>
          <button class="icon-btn" @click="showNewFolder = false"><X :size="18" /></button>
        </div>
        <form class="modal-body" style="display: grid; gap: 12px;" @submit.prevent="createFolder">
          <input v-model.trim="newFolderName" class="input" required placeholder="例如：党员发展流程" />
          <div class="modal-foot" style="padding: 12px 0 0; border-top: 1px solid var(--border);">
            <button type="button" class="btn" @click="showNewFolder = false">取消</button>
            <button type="submit" class="btn btn-primary">创建</button>
          </div>
        </form>
      </div>
    </div>

    <!-- New Page Modal -->
    <div v-if="showNewPage" class="modal-overlay" @click.self="showNewPage = false">
      <div class="modal-card narrow">
        <div class="modal-head">
          <h3>新建 Wiki 页面</h3>
          <button class="icon-btn" @click="showNewPage = false"><X :size="18" /></button>
        </div>
        <form class="modal-body" style="display: grid; gap: 12px;" @submit.prevent="createPage">
          <input v-model.trim="newPageTitle" class="input" required placeholder="输入词条标题…" />
          <div class="modal-foot" style="padding: 12px 0 0; border-top: 1px solid var(--border);">
            <button type="button" class="btn" @click="showNewPage = false">取消</button>
            <button type="submit" class="btn btn-primary">创建并编辑</button>
          </div>
        </form>
      </div>
    </div>

    <!-- AI Compile Docs -> Wiki Modal -->
    <div v-if="showCompile" class="modal-overlay" @click.self="showCompile = false">
      <div class="modal-card narrow">
        <div class="modal-head">
          <h3>AI 编译文档生成 Wiki 词条</h3>
          <button class="icon-btn" @click="showCompile = false"><X :size="18" /></button>
        </div>
        <form class="modal-body" style="display: grid; gap: 12px;" @submit.prevent="runCompile">
          <div>
            <label class="field-label">选择源文档（可多选）</label>
            <div style="max-height: 180px; overflow-y: auto; border: 1px solid var(--border); border-radius: 8px; padding: 8px;">
              <label v-for="d in completedDocs" :key="d.id" style="display: flex; align-items: center; gap: 8px; padding: 4px; font-size: 13px; cursor: pointer;">
                <input v-model="compileDocIds" type="checkbox" :value="d.id" />
                <span>{{ d.title }}</span>
              </label>
            </div>
          </div>
          <div>
            <label class="field-label">保存目录</label>
            <select v-model="compileFolderId" class="select">
              <option value="">未分组</option>
              <option v-for="f in folders" :key="f.id" :value="f.id">{{ f.name }}</option>
            </select>
          </div>
          <div>
            <label class="field-label">编译指令（可选）</label>
            <textarea v-model="compilePrompt" rows="2" class="textarea" placeholder="例如：按阶段整理流程图和所需材料清单，并与现有词条建立双链"></textarea>
          </div>
          <div class="modal-foot" style="padding: 12px 0 0; border-top: 1px solid var(--border);">
            <button type="button" class="btn" @click="showCompile = false">取消</button>
            <button type="submit" class="btn btn-primary" :disabled="compiling || !compileDocIds.length">
              {{ compiling ? 'AI 编译中…' : '开始编译' }}
            </button>
          </div>
        </form>
      </div>
    </div>
  </div>
</template>
