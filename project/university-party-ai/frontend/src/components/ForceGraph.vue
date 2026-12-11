<script setup lang="ts">
import { ref, watch, computed } from 'vue';
import type { GraphEdge, GraphNode } from '../api/client';

const props = defineProps<{
  nodes: GraphNode[];
  edges: GraphEdge[];
  selectedId?: string;
  height?: number;
}>();

const emit = defineEmits<{
  (e: 'select-node', node: GraphNode): void;
}>();

interface LayoutNode extends GraphNode {
  x: number;
  y: number;
  color: string;
}

const PALETTE = ['#b42828', '#2563eb', '#059669', '#d97706', '#7c3aed', '#0891b2', '#db2777'];
const WIDTH = 820;
const HEIGHT = props.height || 520;

const layoutNodes = ref<LayoutNode[]>([]);
const hoveredId = ref('');
const pan = ref({ x: 0, y: 0 });
const zoom = ref(1);

let draggingNodeId = '';
let panning = false;
let lastPt = { x: 0, y: 0 };

const groupColors = computed(() => {
  const map = new Map<string, string>();
  let idx = 0;
  for (const n of props.nodes) {
    const g = n.group || '默认';
    if (!map.has(g)) {
      map.set(g, PALETTE[idx % PALETTE.length]);
      idx++;
    }
  }
  return map;
});

function computeLayout() {
  const n = props.nodes.length;
  if (!n) {
    layoutNodes.value = [];
    return;
  }
  const cx = WIDTH / 2;
  const cy = HEIGHT / 2;
  const radius = Math.min(WIDTH, HEIGHT) * 0.34;

  const pos: LayoutNode[] = props.nodes.map((node, i) => {
    const angle = (2 * Math.PI * i) / n;
    return {
      ...node,
      x: cx + radius * Math.cos(angle),
      y: cy + radius * Math.sin(angle),
      color: groupColors.value.get(node.group || '默认') || PALETTE[0],
    };
  });

  const byId = new Map<string, LayoutNode>(pos.map((p) => [p.id, p]));
  const vx = new Float64Array(n);
  const vy = new Float64Array(n);
  const idToIdx = new Map<string, number>(pos.map((p, i) => [p.id, i]));

  const iterations = Math.min(140, Math.max(60, n * 6));
  const area = WIDTH * HEIGHT;
  const k = Math.sqrt(area / Math.max(n, 1)) * 0.72;

  for (let iter = 0; iter < iterations; iter++) {
    const dispX = new Float64Array(n);
    const dispY = new Float64Array(n);

    // Repulsion
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        const dx = pos[i].x - pos[j].x;
        const dy = pos[i].y - pos[j].y;
        const dist = Math.hypot(dx, dy) || 0.01;
        const force = (k * k) / dist;
        const fx = (dx / dist) * force;
        const fy = (dy / dist) * force;
        dispX[i] += fx;
        dispY[i] += fy;
        dispX[j] -= fx;
        dispY[j] -= fy;
      }
    }

    // Attraction along edges
    for (const e of props.edges) {
      const si = idToIdx.get(e.source);
      const ti = idToIdx.get(e.target);
      if (si === undefined || ti === undefined) continue;
      const dx = pos[si].x - pos[ti].x;
      const dy = pos[si].y - pos[ti].y;
      const dist = Math.hypot(dx, dy) || 0.01;
      const force = (dist * dist) / (k * 1.4);
      const fx = (dx / dist) * force;
      const fy = (dy / dist) * force;
      dispX[si] -= fx;
      dispY[si] -= fy;
      dispX[ti] += fx;
      dispY[ti] += fy;
    }

    // Center gravity + clamp step
    const temp = Math.max(1.5, (1 - iter / iterations) * 28);
    for (let i = 0; i < n; i++) {
      dispX[i] += (cx - pos[i].x) * 0.05;
      dispY[i] += (cy - pos[i].y) * 0.05;
      const d = Math.hypot(dispX[i], dispY[i]) || 0.01;
      vx[i] = (dispX[i] / d) * Math.min(d, temp);
      vy[i] = (dispY[i] / d) * Math.min(d, temp);
      pos[i].x = Math.max(48, Math.min(WIDTH - 48, pos[i].x + vx[i]));
      pos[i].y = Math.max(48, Math.min(HEIGHT - 48, pos[i].y + vy[i]));
    }
  }
  void byId;
  layoutNodes.value = pos;
}

watch(() => [props.nodes, props.edges], computeLayout, { immediate: true, deep: true });

const nodeMap = computed(() => new Map(layoutNodes.value.map((n) => [n.id, n])));

const activeFocusId = computed(() => hoveredId.value || props.selectedId || '');

const connectedIds = computed(() => {
  const focus = activeFocusId.value;
  if (!focus) return null;
  const set = new Set<string>([focus]);
  for (const e of props.edges) {
    if (e.source === focus) set.add(e.target);
    if (e.target === focus) set.add(e.source);
  }
  return set;
});

function nodeRadius(n: LayoutNode): number {
  return Math.min(24, 11 + Math.sqrt(Math.max(0, n.degree)) * 3.2);
}

function onWheel(e: WheelEvent) {
  e.preventDefault();
  const delta = e.deltaY > 0 ? 0.9 : 1.1;
  zoom.value = Math.max(0.4, Math.min(2.6, zoom.value * delta));
}

function onCanvasMouseDown(e: MouseEvent) {
  if (draggingNodeId) return;
  panning = true;
  lastPt = { x: e.clientX, y: e.clientY };
}

function onNodeMouseDown(e: MouseEvent, id: string) {
  e.stopPropagation();
  draggingNodeId = id;
  lastPt = { x: e.clientX, y: e.clientY };
}

function onMouseMove(e: MouseEvent) {
  const dx = (e.clientX - lastPt.x) / zoom.value;
  const dy = (e.clientY - lastPt.y) / zoom.value;
  if (draggingNodeId) {
    const target = layoutNodes.value.find((n) => n.id === draggingNodeId);
    if (target) {
      target.x += dx;
      target.y += dy;
    }
    lastPt = { x: e.clientX, y: e.clientY };
  } else if (panning) {
    pan.value.x += dx * zoom.value;
    pan.value.y += dy * zoom.value;
    lastPt = { x: e.clientX, y: e.clientY };
  }
}

function onMouseUp() {
  draggingNodeId = '';
  panning = false;
}

function resetView() {
  zoom.value = 1;
  pan.value = { x: 0, y: 0 };
}
</script>

<template>
  <div style="position: relative; border: 1px solid var(--border); border-radius: 12px; background: #fcfcfd; overflow: hidden;">
    <!-- Legend & Controls -->
    <div style="position: absolute; top: 10px; left: 12px; right: 12px; display: flex; justify-content: space-between; align-items: center; pointer-events: none; z-index: 5;">
      <div style="display: flex; flex-wrap: wrap; gap: 6px; pointer-events: auto;">
        <span
          v-for="[grp, color] in Array.from(groupColors.entries())"
          :key="grp"
          class="badge"
          style="background: rgba(255,255,255,0.92); border: 1px solid var(--border);"
        >
          <span :style="{ width: '8px', height: '8px', borderRadius: '50%', background: color, display: 'inline-block' }"></span>
          {{ grp }}
        </span>
      </div>
      <div style="display: flex; gap: 6px; pointer-events: auto;">
        <button class="btn btn-sm" @click="zoom = Math.min(2.6, zoom * 1.15)">+</button>
        <button class="btn btn-sm" @click="zoom = Math.max(0.4, zoom * 0.85)">-</button>
        <button class="btn btn-sm" @click="resetView">重置视角</button>
      </div>
    </div>

    <div v-if="!nodes.length" :style="{ height: `${HEIGHT}px` }" style="display: grid; place-items: center; color: var(--text-muted); font-size: 13px;">
      暂无图谱节点，请先建立页面双链或执行知识图谱抽取
    </div>

    <svg
      v-else
      :viewBox="`0 0 ${WIDTH} ${HEIGHT}`"
      :style="{ width: '100%', height: `${HEIGHT}px`, display: 'block', cursor: panning ? 'grabbing' : 'grab', userSelect: 'none' }"
      @wheel="onWheel"
      @mousedown="onCanvasMouseDown"
      @mousemove="onMouseMove"
      @mouseup="onMouseUp"
      @mouseleave="onMouseUp"
    >
      <defs>
        <marker id="arrow-head" viewBox="0 0 10 10" refX="19" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="#cbd5e1" />
        </marker>
      </defs>
      <g :transform="`translate(${pan.x}, ${pan.y}) scale(${zoom})`">
        <!-- Edges -->
        <g v-for="(edge, ei) in edges" :key="edge.id || ei">
          <template v-if="nodeMap.get(edge.source) && nodeMap.get(edge.target)">
            <line
              :x1="nodeMap.get(edge.source)!.x"
              :y1="nodeMap.get(edge.source)!.y"
              :x2="nodeMap.get(edge.target)!.x"
              :y2="nodeMap.get(edge.target)!.y"
              :stroke="connectedIds && (!connectedIds.has(edge.source) || !connectedIds.has(edge.target)) ? '#eef0f3' : '#94a3b8'"
              :stroke-width="activeFocusId && (edge.source === activeFocusId || edge.target === activeFocusId) ? 2 : 1.2"
              marker-end="url(#arrow-head)"
            />
            <text
              v-if="edge.label && (!connectedIds || (connectedIds.has(edge.source) && connectedIds.has(edge.target)))"
              :x="(nodeMap.get(edge.source)!.x + nodeMap.get(edge.target)!.x) / 2"
              :y="(nodeMap.get(edge.source)!.y + nodeMap.get(edge.target)!.y) / 2 - 4"
              text-anchor="middle"
              font-size="10"
              fill="#64748b"
            >
              {{ edge.label }}
            </text>
          </template>
        </g>

        <!-- Nodes -->
        <g
          v-for="node in layoutNodes"
          :key="node.id"
          style="cursor: pointer;"
          :opacity="connectedIds && !connectedIds.has(node.id) ? 0.25 : 1"
          @mouseenter="hoveredId = node.id"
          @mouseleave="hoveredId = ''"
          @mousedown="onNodeMouseDown($event, node.id)"
          @click.stop="emit('select-node', node)"
        >
          <circle
            :cx="node.x"
            :cy="node.y"
            :r="nodeRadius(node)"
            :fill="node.color"
            :stroke="selectedId === node.id ? '#111827' : '#ffffff'"
            :stroke-width="selectedId === node.id ? 3 : 2"
          />
          <text
            :x="node.x"
            :y="node.y + nodeRadius(node) + 14"
            text-anchor="middle"
            font-size="11.5"
            font-weight="600"
            fill="#1f2329"
          >
            {{ node.title.length > 14 ? node.title.slice(0, 14) + '…' : node.title }}
          </text>
        </g>
      </g>
    </svg>
  </div>
</template>
