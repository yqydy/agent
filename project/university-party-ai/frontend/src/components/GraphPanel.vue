<script setup lang="ts">
import { ref, onMounted, watch } from 'vue';
import { Sparkles, Plus, Search, Trash2, Link2, X } from 'lucide-vue-next';
import {
  api,
  type GraphEdge,
  type GraphEntityDetail,
  type GraphNode,
} from '../api/client';
import ForceGraph from './ForceGraph.vue';

const props = defineProps<{
  kbId: string;
}>();

const emit = defineEmits<{
  (e: 'changed'): void;
}>();

const nodes = ref<GraphNode[]>([]);
const edges = ref<GraphEdge[]>([]);
const relationTypes = ref<string[]>([]);
const searchQ = ref('');
const filterRel = ref('');
const selectedEntity = ref<GraphEntityDetail | null>(null);
const extracting = ref(false);
const statusMsg = ref('');

// Modals
const showAddEntity = ref(false);
const entName = ref('');
const entType = ref('制度');
const entDesc = ref('');
const showAddRel = ref(false);
const relSrcId = ref('');
const relTgtId = ref('');
const relType = ref('包含');
const relDesc = ref('');

async function loadGraph() {
  const params = new URLSearchParams();
  if (searchQ.value.trim()) params.set('q', searchQ.value.trim());
  if (filterRel.value) params.set('relation_type', filterRel.value);
  const qs = params.toString() ? `?${params.toString()}` : '';
  const res = await api<{ nodes: GraphNode[]; edges: GraphEdge[]; relation_types: string[] }>(
    `/api/kbs/${props.kbId}/graph${qs}`,
  );
  nodes.value = res.nodes;
  edges.value = res.edges;
  relationTypes.value = res.relation_types;
}

onMounted(loadGraph);
watch(() => props.kbId, () => {
  selectedEntity.value = null;
  loadGraph();
});

async function selectNode(node: GraphNode) {
  selectedEntity.value = await api<GraphEntityDetail>(`/api/graph/entities/${node.id}`);
}

async function runExtract() {
  extracting.value = true;
  statusMsg.value = '正在调用对话模型从已完成文档中抽取实体与关系…';
  try {
    const res = await api<{ processed_docs: number; new_entities: number; new_relations: number }>(
      `/api/kbs/${props.kbId}/graph/extract`,
      { method: 'POST', body: JSON.stringify({ doc_ids: [] }) },
    );
    statusMsg.value = `抽取完成：处理 ${res.processed_docs} 篇文档，新增 ${res.new_entities} 个实体、${res.new_relations} 条关系。`;
    await loadGraph();
    emit('changed');
  } catch (e) {
    statusMsg.value = `抽取失败：${(e as Error).message}`;
  } finally {
    extracting.value = false;
  }
}

async function createEntity() {
  await api(`/api/kbs/${props.kbId}/graph/entities`, {
    method: 'POST',
    body: JSON.stringify({ name: entName.value, entity_type: entType.value, description: entDesc.value }),
  });
  showAddEntity.value = false;
  entName.value = '';
  entDesc.value = '';
  await loadGraph();
  emit('changed');
}

async function deleteEntity(id: string) {
  if (!confirm('确认删除该实体及其关联关系？')) return;
  await api(`/api/graph/entities/${id}`, { method: 'DELETE' });
  selectedEntity.value = null;
  await loadGraph();
  emit('changed');
}

async function createRelation() {
  await api(`/api/kbs/${props.kbId}/graph/relations`, {
    method: 'POST',
    body: JSON.stringify({
      source_entity_id: relSrcId.value,
      target_entity_id: relTgtId.value,
      relation_type: relType.value,
      description: relDesc.value,
    }),
  });
  showAddRel.value = false;
  relDesc.value = '';
  await loadGraph();
  if (selectedEntity.value) {
    selectedEntity.value = await api<GraphEntityDetail>(`/api/graph/entities/${selectedEntity.value.id}`);
  }
}

async function deleteRelation(rid: string) {
  await api(`/api/graph/relations/${rid}`, { method: 'DELETE' });
  await loadGraph();
  if (selectedEntity.value) {
    selectedEntity.value = await api<GraphEntityDetail>(`/api/graph/entities/${selectedEntity.value.id}`);
  }
}
</script>

<template>
  <div>
    <!-- Toolbar -->
    <div style="display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 14px;">
      <div style="position: relative; width: 220px;">
        <Search :size="14" style="position: absolute; left: 10px; top: 10px; color: var(--text-muted);" />
        <input v-model="searchQ" class="input" style="padding-left: 30px;" placeholder="搜索实体名称或类型…" @keydown.enter="loadGraph" />
      </div>
      <select v-model="filterRel" class="select" style="width: 150px;" @change="loadGraph">
        <option value="">全部关系类型</option>
        <option v-for="rt in relationTypes" :key="rt" :value="rt">{{ rt }}</option>
      </select>
      <button class="btn btn-sm" @click="loadGraph">筛选</button>

      <div style="margin-left: auto; display: flex; gap: 8px; flex-wrap: wrap;">
        <button class="btn btn-sm" @click="showAddEntity = true"><Plus :size="13" /> 新增实体</button>
        <button class="btn btn-sm" :disabled="nodes.length < 2" @click="relSrcId = nodes[0]?.id || ''; relTgtId = nodes[1]?.id || ''; showAddRel = true">
          <Link2 :size="13" /> 新增关系
        </button>
        <button id="extractGraphBtn" class="btn btn-primary btn-sm" :disabled="extracting" @click="runExtract">
          <Sparkles :size="13" /> {{ extracting ? '抽取中…' : 'AI 抽取知识图谱' }}
        </button>
      </div>
    </div>

    <p v-if="statusMsg" style="font-size: 12.5px; color: var(--accent); margin-bottom: 10px;">{{ statusMsg }}</p>

    <div style="display: grid; grid-template-columns: 1fr 330px; gap: 16px; align-items: start;">
      <ForceGraph :nodes="nodes" :edges="edges" :selected-id="selectedEntity?.id" @select-node="selectNode" />

      <!-- Inspector -->
      <div style="border: 1px solid var(--border); border-radius: 12px; padding: 16px; background: #fff; min-height: 520px; max-height: 520px; overflow-y: auto;">
        <template v-if="selectedEntity">
          <div style="display: flex; justify-content: space-between; align-items: start; gap: 8px;">
            <div>
              <span class="badge badge-accent">{{ selectedEntity.entity_type }}</span>
              <h3 style="margin: 6px 0 4px; font-size: 17px;">{{ selectedEntity.name }}</h3>
            </div>
            <button class="btn btn-sm btn-danger" @click="deleteEntity(selectedEntity.id)"><Trash2 :size="13" /></button>
          </div>
          <p style="font-size: 13px; color: var(--text-secondary); line-height: 1.6; margin: 8px 0 14px;">
            {{ selectedEntity.description || '暂无描述' }}
          </p>

          <strong style="font-size: 12.5px; display: block; margin-bottom: 8px;">
            关联关系 ({{ selectedEntity.relations.length }})
          </strong>
          <div style="display: flex; flex-direction: column; gap: 6px; margin-bottom: 16px;">
            <div
              v-for="r in selectedEntity.relations"
              :key="r.id"
              style="border: 1px solid var(--border-soft); border-radius: 8px; padding: 7px 10px; font-size: 12px; display: flex; justify-content: space-between; align-items: center; gap: 6px;"
            >
              <span>{{ r.source_name }} <span class="badge">{{ r.relation_type }}</span> {{ r.target_name }}</span>
              <button class="mini-icon-btn" @click="deleteRelation(r.id)"><X :size="12" /></button>
            </div>
          </div>

          <strong style="font-size: 12.5px; display: block; margin-bottom: 8px;">
            支撑文档片段 ({{ selectedEntity.source_chunks.length }})
          </strong>
          <div style="display: flex; flex-direction: column; gap: 8px;">
            <div
              v-for="sc in selectedEntity.source_chunks"
              :key="sc.id"
              style="background: #fafafa; border: 1px solid var(--border-soft); border-radius: 8px; padding: 8px 10px; font-size: 12px;"
            >
              <div style="font-weight: 600; margin-bottom: 4px;">{{ sc.doc_title }} <span v-if="sc.page_no">· P{{ sc.page_no }}</span></div>
              <div style="color: var(--text-secondary); line-height: 1.5;">{{ sc.content.slice(0, 180) }}{{ sc.content.length > 180 ? '…' : '' }}</div>
            </div>
          </div>
        </template>
        <div v-else style="height: 100%; display: grid; place-items: center; color: var(--text-muted); font-size: 13px; text-align: center; padding: 20px;">
          共 {{ nodes.length }} 个实体 · {{ edges.length }} 条关系。<br />点击左侧图谱节点查看详情与关联原文。
        </div>
      </div>
    </div>

    <!-- Add Entity Modal -->
    <div v-if="showAddEntity" class="modal-overlay" @click.self="showAddEntity = false">
      <div class="modal-card narrow">
        <div class="modal-head">
          <h3>新增图谱实体</h3>
          <button class="icon-btn" @click="showAddEntity = false"><X :size="18" /></button>
        </div>
        <form class="modal-body" style="display: grid; gap: 12px;" @submit.prevent="createEntity">
          <div>
            <label class="field-label">实体名称</label>
            <input v-model.trim="entName" class="input" required placeholder="例如：预备党员转正" />
          </div>
          <div>
            <label class="field-label">实体类型</label>
            <input v-model.trim="entType" class="input" placeholder="如：制度 / 阶段 / 组织 / 材料" />
          </div>
          <div>
            <label class="field-label">描述说明</label>
            <textarea v-model="entDesc" rows="3" class="textarea"></textarea>
          </div>
          <div class="modal-foot" style="padding: 12px 0 0; border-top: 1px solid var(--border);">
            <button type="button" class="btn" @click="showAddEntity = false">取消</button>
            <button type="submit" class="btn btn-primary">创建</button>
          </div>
        </form>
      </div>
    </div>

    <!-- Add Relation Modal -->
    <div v-if="showAddRel" class="modal-overlay" @click.self="showAddRel = false">
      <div class="modal-card narrow">
        <div class="modal-head">
          <h3>新增实体关系</h3>
          <button class="icon-btn" @click="showAddRel = false"><X :size="18" /></button>
        </div>
        <form class="modal-body" style="display: grid; gap: 12px;" @submit.prevent="createRelation">
          <div>
            <label class="field-label">起始实体</label>
            <select v-model="relSrcId" class="select">
              <option v-for="n in nodes" :key="n.id" :value="n.id">{{ n.title }}</option>
            </select>
          </div>
          <div>
            <label class="field-label">关系类型</label>
            <input v-model.trim="relType" class="input" required placeholder="如：包含 / 前置步骤 / 依据" />
          </div>
          <div>
            <label class="field-label">目标实体</label>
            <select v-model="relTgtId" class="select">
              <option v-for="n in nodes" :key="n.id" :value="n.id">{{ n.title }}</option>
            </select>
          </div>
          <div>
            <label class="field-label">关系说明（可选）</label>
            <input v-model="relDesc" class="input" />
          </div>
          <div class="modal-foot" style="padding: 12px 0 0; border-top: 1px solid var(--border);">
            <button type="button" class="btn" @click="showAddRel = false">取消</button>
            <button type="submit" class="btn btn-primary">创建</button>
          </div>
        </form>
      </div>
    </div>
  </div>
</template>
