<script setup lang="ts">
import { ref, computed } from 'vue';
import { FlaskConical, ExternalLink } from 'lucide-vue-next';
import { api, type ModelConfig, type RetrieveHit } from '../api/client';

const props = defineProps<{
  kbId: string;
  models: ModelConfig[];
}>();

const emit = defineEmits<{
  (e: 'jump-to-chunk', docId: string): void;
}>();

const query = ref('');
const mode = ref<'hybrid' | 'vector' | 'keyword'>('hybrid');
const embeddingTopK = ref(20);
const vectorThreshold = ref(0.2);
const keywordThreshold = ref(0.3);
const enableRerank = ref(false);
const rerankModelId = ref('');
const rerankTopK = ref(10);
const rerankThreshold = ref(0.3);
const enableMmr = ref(true);
const expandQuery = ref(true);
const includeWiki = ref(true);
const includeGraph = ref(true);

const running = ref(false);
const errorMsg = ref('');
const elapsedMs = ref<number | null>(null);
const hits = ref<RetrieveHit[]>([]);
const hasTested = ref(false);

const rerankModels = computed(() => props.models.filter((m) => m.type === 'rerank'));

function highlightText(text: string): string {
  const esc = text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
  const terms = Array.from(
    new Set(
      query.value
        .trim()
        .split(/[\s,，。？！?!；;、]+/)
        .map((t) => t.trim())
        .filter((t) => t.length >= 2),
    ),
  );
  if (!terms.length) return esc;
  let out = esc;
  for (const term of terms.slice(0, 8)) {
    const safe = term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    out = out.replace(new RegExp(safe, 'gi'), (m) => `<mark style="background:#fef08a;padding:0 2px;border-radius:3px;">${m}</mark>`);
  }
  return out;
}

async function runTest() {
  if (!query.value.trim() || running.value) return;
  running.value = true;
  errorMsg.value = '';
  try {
    const res = await api<{ elapsed_ms: number; hits: RetrieveHit[] }>('/api/retrieve-test', {
      method: 'POST',
      body: JSON.stringify({
        query: query.value.trim(),
        kb_ids: [props.kbId],
        mode: mode.value,
        embedding_top_k: embeddingTopK.value,
        vector_threshold: vectorThreshold.value,
        keyword_threshold: keywordThreshold.value,
        enable_rerank: enableRerank.value,
        rerank_model_id: rerankModelId.value,
        rerank_top_k: rerankTopK.value,
        rerank_threshold: rerankThreshold.value,
        enable_mmr: enableMmr.value,
        enable_query_expansion: expandQuery.value,
        include_wiki: includeWiki.value,
        include_graph: includeGraph.value,
      }),
    });
    elapsedMs.value = res.elapsed_ms;
    hits.value = res.hits;
    hasTested.value = true;
  } catch (e) {
    errorMsg.value = (e as Error).message;
  } finally {
    running.value = false;
  }
}
</script>

<template>
  <div style="display: grid; grid-template-columns: 310px 1fr; gap: 18px; align-items: start;">
    <!-- Left Parameters -->
    <div style="border: 1px solid var(--border); border-radius: 12px; padding: 16px; background: #fafafa;">
      <h4 style="margin: 0 0 12px; font-size: 14px;">检索参数配置</h4>

      <div style="display: grid; gap: 12px;">
        <div>
          <label class="field-label">检索模式</label>
          <select v-model="mode" class="select">
            <option value="hybrid">混合检索（向量 + 全文 RRF）</option>
            <option value="vector">仅语义向量检索</option>
            <option value="keyword">仅关键词全文检索 (BM25)</option>
          </select>
        </div>

        <label v-if="mode !== 'vector'"><input v-model="expandQuery" type="checkbox" /> 扩展相近问法</label>
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px;">
          <div>
            <label class="field-label">召回 Top-K</label>
            <input v-model.number="embeddingTopK" type="number" min="1" max="100" class="input" />
          </div>
          <div>
            <label class="field-label">向量阈值</label>
            <input v-model.number="vectorThreshold" type="number" min="0" max="1" step="0.05" class="input" />
          </div>
        </div>

        <div>
          <label class="field-label">关键词阈值</label>
          <input v-model.number="keywordThreshold" type="number" min="0" max="1" step="0.05" class="input" />
        </div>

        <div style="display: flex; align-items: center; justify-content: space-between; padding-top: 6px; border-top: 1px solid var(--border);">
          <span style="font-size: 12.5px; font-weight: 600; color: var(--text-secondary);">MMR 多样性去重</span>
          <label class="switch">
            <input v-model="enableMmr" type="checkbox" />
            <span class="slider"></span>
          </label>
        </div>

        <div style="display: flex; align-items: center; justify-content: space-between; padding-top: 6px; border-top: 1px solid var(--border);">
          <span style="font-size: 12.5px; font-weight: 600; color: var(--text-secondary);">联合检索 Wiki 页面</span>
          <label class="switch">
            <input v-model="includeWiki" type="checkbox" />
            <span class="slider"></span>
          </label>
        </div>

        <div style="display: flex; align-items: center; justify-content: space-between; padding-top: 6px; border-top: 1px solid var(--border);">
          <span style="font-size: 12.5px; font-weight: 600; color: var(--text-secondary);">联合知识图谱 GraphRAG</span>
          <label class="switch">
            <input v-model="includeGraph" type="checkbox" />
            <span class="slider"></span>
          </label>
        </div>

        <div style="display: flex; align-items: center; justify-content: space-between; padding-top: 6px; border-top: 1px solid var(--border);">
          <span style="font-size: 12.5px; font-weight: 600; color: var(--text-secondary);">启用 Rerank 重排</span>
          <label class="switch">
            <input v-model="enableRerank" type="checkbox" :disabled="!rerankModels.length" />
            <span class="slider"></span>
          </label>
        </div>

        <div v-if="enableRerank && rerankModels.length" style="display: grid; gap: 8px;">
          <div>
            <label class="field-label">Rerank 模型</label>
            <select v-model="rerankModelId" class="select">
              <option value="">默认 Rerank 模型</option>
              <option v-for="rm in rerankModels" :key="rm.id" :value="rm.id">{{ rm.name }}</option>
            </select>
          </div>
          <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px;">
            <div>
              <label class="field-label">Rerank Top-K</label>
              <input v-model.number="rerankTopK" type="number" min="1" max="50" class="input" />
            </div>
            <div>
              <label class="field-label">重排阈值</label>
              <input v-model.number="rerankThreshold" type="number" min="0" max="1" step="0.05" class="input" />
            </div>
          </div>
        </div>
        <p v-else-if="!rerankModels.length" style="margin: 0; font-size: 11.5px; color: var(--text-muted);">
          提示：在「模型设置」添加 Rerank 模型后即可开启精排测试。
        </p>
      </div>
    </div>

    <!-- Right Query & Results -->
    <div>
      <form style="display: flex; gap: 10px; margin-bottom: 14px;" @submit.prevent="runTest">
        <input
          id="retrieveTestQuery"
          v-model="query"
          class="input"
          placeholder="输入测试问题或关键词，验证知识库检索命中效果（不消耗对话模型额度）…"
        />
        <button id="runRetrieveTest" type="submit" class="btn btn-primary" :disabled="running || !query.trim()" style="white-space: nowrap;">
          <FlaskConical :size="15" /> {{ running ? '检索中…' : '开始测试' }}
        </button>
      </form>

      <p v-if="errorMsg" style="color: #dc2626; font-size: 13px;">{{ errorMsg }}</p>

      <div v-if="hasTested" style="display: flex; justify-content: space-between; font-size: 12.5px; color: var(--text-secondary); margin-bottom: 12px;">
        <span>命中 <strong>{{ hits.length }}</strong> 条分段</span>
        <span v-if="elapsedMs !== null">耗时 {{ elapsedMs }} ms</span>
      </div>

      <div v-if="!hasTested" style="text-align: center; padding: 54px 20px; border: 1px dashed var(--border); border-radius: 12px; color: var(--text-muted); font-size: 13px;">
        输入问题后点击「开始测试」，即可查看每个命中分段的综合得分、向量余弦分、关键词 BM25 分与 Rerank 精排分。
      </div>
      <div v-else-if="!hits.length" style="text-align: center; padding: 48px 20px; border: 1px dashed var(--border); border-radius: 12px; color: var(--text-muted); font-size: 13px;">
        未检索到满足当前阈值的分段，可尝试调低向量/关键词阈值或切换检索模式。
      </div>

      <div v-else style="display: flex; flex-direction: column; gap: 12px;">
        <div
          v-for="(hit, idx) in hits"
          :key="hit.chunk_id"
          style="border: 1px solid var(--border); border-radius: 10px; padding: 14px; background: #fff;"
        >
          <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; flex-wrap: wrap;">
            <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
              <span class="badge badge-accent">Top {{ idx + 1 }}</span>
              <strong style="font-size: 13.5px;">{{ hit.doc_title }}</strong>
              <span v-if="hit.scope_label" class="badge badge-green">{{ hit.scope_label }}</span>
              <span v-if="hit.match_sources.includes('expansion')" class="badge">近义词命中</span>
              <span v-if="hit.page_no" class="badge">第 {{ hit.page_no }} 页</span>
              <span v-if="hit.section_title" class="badge">{{ hit.section_title }}</span>
              <span v-if="hit.matched_question && hit.match_sources.includes('generated_question')" class="badge badge-blue">关联问题命中</span>
              <span v-if="hit.match_sources.includes('graph')" class="badge badge-amber">图谱增强</span>
              <span v-if="hit.chunk_type === 'wiki'" class="badge badge-blue">Wiki</span>
              <span v-if="hit.chunk_type === 'faq'" class="badge badge-green">FAQ 命中</span>
            </div>
            <button
              v-if="hit.chunk_type !== 'faq' && hit.chunk_type !== 'wiki'"
              class="btn btn-sm"
              @click="emit('jump-to-chunk', hit.doc_id)"
            >
              <ExternalLink :size="12" /> 查看分段
            </button>
          </div>

          <div style="display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; font-size: 11.5px;">
            <span class="badge badge-accent">综合分 {{ hit.final_score.toFixed(4) }}</span>
            <span class="badge">向量 {{ hit.vector_score.toFixed(4) }}</span>
            <span class="badge">关键词 {{ hit.keyword_score.toFixed(4) }}</span>
            <span class="badge">原文匹配 {{ hit.evidence_score.toFixed(4) }}</span>
            <span class="badge">RRF {{ hit.rrf_score.toFixed(4) }}</span>
            <span v-if="hit.rerank_score" class="badge badge-green">Rerank {{ hit.rerank_score.toFixed(4) }}</span>
          </div>

          <details v-if="hit.matched_passage" style="margin-bottom: 8px; font-size: 13px;">
            <summary>查看匹配的子段</summary>
            <p>{{ hit.matched_passage }}</p>
          </details>
          <div v-if="hit.matched_question" style="font-size: 12px; color: #1e40af; margin-bottom: 6px;">
            命中生成问法：{{ hit.matched_question }}
          </div>

          <div style="font-size: 13.5px; line-height: 1.65; white-space: pre-wrap;" v-html="highlightText(hit.content)" />

          <div
            v-if="hit.answer_content"
            style="margin-top: 8px; padding: 8px 10px; border-radius: 6px; background: #f8fafc; border-left: 3px solid var(--accent); font-size: 13px;"
          >
            <strong>标准答案：</strong>{{ hit.answer_content }}
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
