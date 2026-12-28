<script setup lang="ts">
/**
 * 项目甘特（B5 / 0.51.0 / FB202612280001）：
 * - 左侧任务栏用 HTML 渲染：同层级左侧对齐，下一层级向右缩进 2 字符（`2em`），按 WBS 层级顺序排列
 *   （不再按开始日期乱序）；左栏与图表行高严格按 category band 几何对齐；
 * - 左右栏之间带可拖拽分隔条：任务栏宽度支持动态拉伸（拖动 / 键盘方向键 / 双击恢复默认）；
 * - 右栏 ECharts 画条 / 里程碑菱形、进度高亮、关键路径描边、今日线与前置连线；
 *   颜色取自 `--bs-*` 语义令牌（canvas 不识别 `var()`，经 resolveToken/statusColor 解析）。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import * as echarts from 'echarts/core'
import { CustomChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { ProjectTask } from '@/api/types'
import { statusColor, resolveToken, watchChartTheme } from '@/utils/chartTheme'
import { buildGanttRows, indentEm } from './ganttModel'

echarts.use([CustomChart, GridComponent, TooltipComponent, CanvasRenderer])

defineOptions({ name: 'ProjectGantt' })

const props = defineProps<{
  items: ProjectTask[]
  loading?: boolean
}>()

const emit = defineEmits<{
  (e: 'open', item: ProjectTask): void
}>()

const { t } = useI18n()

// 与 ECharts grid 严格一致，保证左侧 HTML 行与右栏 category band 一一对齐
const GRID_TOP = 8
const GRID_BOTTOM = 26
const GRID_LEFT = 8
const GRID_RIGHT = 28

const DEFAULT_LEFT_WIDTH = 260
const MIN_LEFT_WIDTH = 160
const MAX_LEFT_WIDTH = 640
const WIDTH_STORAGE_KEY = 'bs.projectGanttTaskColWidth'

function clampWidth(v: number): number {
  return Math.max(MIN_LEFT_WIDTH, Math.min(MAX_LEFT_WIDTH, Math.round(v)))
}

function readInitialWidth(): number {
  try {
    const raw = Number(localStorage.getItem(WIDTH_STORAGE_KEY) || 0)
    if (raw >= MIN_LEFT_WIDTH && raw <= MAX_LEFT_WIDTH) return Math.round(raw)
  } catch {
    /* localStorage 不可用时用默认宽度 */
  }
  return DEFAULT_LEFT_WIDTH
}

const leftWidth = ref(readInitialWidth())
const plotHeight = ref(300)

const STATUS_KEYS: { value: string; labelKey: string }[] = [
  { value: 'pending', labelKey: 'project.status.pending' },
  { value: 'doing', labelKey: 'project.status.doing' },
  { value: 'done', labelKey: 'project.status.done' },
  { value: 'delayed', labelKey: 'project.status.delayed' },
]

const statusColors = ref<Record<string, string>>({})

function refreshColors() {
  const m: Record<string, string> = {}
  for (const s of STATUS_KEYS) m[s.value] = statusColor(s.value)
  statusColors.value = m
}

const ganttModel = computed(() => buildGanttRows(props.items))
const rows = computed(() => ganttModel.value.rows)
const noDateCount = computed(() => ganttModel.value.noDateCount)
const bandHeight = computed(() => plotHeight.value / Math.max(rows.value.length, 1))

const legendStatuses = computed(() => {
  const present = new Set<string>(rows.value.map((r) => r.item.status))
  return STATUS_KEYS.filter((s) => present.has(s.value))
})

const criticalColor = ref('')
const todayColor = ref('')
const linkColor = ref('')

function refreshExtraColors() {
  // 兜底字面值与 resolveToken 同行（scan:colors 只放行含 resolveToken( 的行）
  criticalColor.value = resolveToken('--bs-color-semantic-warning', '#e6a23c')
  todayColor.value = resolveToken('--bs-color-semantic-danger', '#f56c6c')
  linkColor.value = resolveToken('--bs-color-fg-muted', '#909399')
}

/** 本行的前置行（按 WBS 编码或行 id 匹配，找不到就跳过） */
function predecessors(idx: number) {
  const row = rows.value[idx]
  if (!row) return []
  const keys = String(row.item.dependsOn || '')
    .split(',')
    .map((k) => k.trim())
    .filter(Boolean)
  const out: typeof rows.value = []
  for (const key of keys) {
    const hit = rows.value.find(
      (r, i) => i !== idx && (String(r.item.id) === key || (!!r.item.wbsCode && r.item.wbsCode === key)),
    )
    if (hit) out.push(hit)
  }
  return out
}

const chartWrapEl = ref<HTMLDivElement>()
const chartEl = ref<HTMLDivElement>()
let chart: echarts.ECharts | null = null
let resizeObserver: ResizeObserver | null = null

/**
 * 里程碑渲染为菱形，普通任务渲染为「底条 + 进度段」双矩形。
 */
function renderItem(_params: any, api: any) {
  const idx = api.value(0)
  const start = api.coord([api.value(1), idx])
  const end = api.coord([api.value(2), idx])
  const size = api.size([0, 1]) as number[]
  const height = Math.min((size[1] ?? 24) * 0.6, 18)
  const progress = Math.max(0, Math.min(100, Number(api.value(3)) || 0))
  const milestone = Boolean(api.value(4))
  const color = statusColors.value[String(api.value(5))] ?? statusColor('')

  if (milestone) {
    const r = height / 2
    const cx = ((start[0] ?? 0) + (end[0] ?? 0)) / 2
    const cy = start[1] ?? 0
    return {
      type: 'polygon',
      shape: { points: [[cx, cy - r], [cx + r, cy], [cx, cy + r], [cx - r, cy]] },
      style: { fill: color },
    }
  }

  const width = Math.max((end[0] ?? 0) - (start[0] ?? 0), 3)
  const critical = Boolean(api.value(6))
  const children: any[] = [
    {
      type: 'rect',
      shape: {
        x: start[0] ?? 0,
        y: (start[1] ?? 0) - height / 2,
        width,
        height,
        r: 3,
      },
      style: {
        fill: resolveToken('--bs-color-fill-light', '#ebeef5'),
        ...(critical ? { stroke: criticalColor.value, lineWidth: 1.5 } : {}),
      },
    },
  ]

  // 今日线：按行画一段细矩形（整列连起来就是一条竖线）
  const todayX = api.coord([Date.now(), idx])[0] as number
  const rowHeight = (size[1] ?? 24) as number
  if (Number.isFinite(todayX)) {
    children.push({
      type: 'rect',
      shape: { x: todayX, y: (start[1] ?? 0) - rowHeight / 2, width: 1.5, height: rowHeight },
      style: { fill: todayColor.value },
    })
  }

  // 前置连线：前置行尾部 → 本行起点的折线
  for (const pred of predecessors(idx)) {
    const predIdx = rows.value.indexOf(pred)
    const from = api.coord([pred.end, predIdx])
    const to = api.coord([api.value(1), idx])
    const fx = from[0] as number
    const fy = from[1] as number
    const tx = to[0] as number
    const ty = to[1] as number
    if (![fx, fy, tx, ty].every(Number.isFinite)) continue
    const elbow = Math.max(fx + 8, Math.min(tx - 8, fx + 14))
    children.push({
      type: 'polyline',
      shape: { points: [[fx, fy], [elbow, fy], [elbow, ty], [tx, ty]] },
      style: { stroke: linkColor.value, lineWidth: 1, fill: 'none' },
    })
  }
  if (progress > 0) {
    children.push({
      type: 'rect',
      shape: {
        x: start[0] ?? 0,
        y: (start[1] ?? 0) - height / 2,
        width: Math.max((width * progress) / 100, 2),
        height,
        r: 3,
      },
      style: { fill: color },
    })
  }
  return { type: 'group', children }
}

function fmtDate(ts: number): string {
  const d = new Date(ts)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

function buildOption() {
  const data = rows.value
  return {
    animation: false,
    tooltip: {
      trigger: 'item',
      formatter: (p: any) => {
        const r = data[p.dataIndex]
        if (!r) return ''
        const statusKey = STATUS_KEYS.find((s) => s.value === r.item.status)
        const statusLabel = statusKey ? t(statusKey.labelKey) : r.item.status
        return [
          `<b>${r.item.wbsCode || r.item.taskNo || '-'}</b> ${r.item.taskName || ''}`,
          `${t('project.center.col.critical')}: ${r.item.isCritical ? t('common.action.yes') : t('common.action.no')}`,
          `${t('project.center.col.depends')}: ${r.item.dependsOn || '-'}`,
          `${t('project.status.pending')}: ${statusLabel}`,
          `${t('project.groupCode')}: ${r.item.groupText || r.item.groupCode || '-'}`,
          `${t('project.ownerName')}: ${r.item.ownerName || '-'}`,
          `${t('project.startDate')}: ${fmtDate(r.start)}`,
          `${t('project.endDate')}: ${fmtDate(r.end)}`,
          `${t('project.progress')}: ${r.item.progress || 0}%`,
        ].join('<br/>')
      },
    },
    grid: { left: GRID_LEFT, right: GRID_RIGHT, top: GRID_TOP, bottom: GRID_BOTTOM, containLabel: false },
    xAxis: {
      type: 'time',
      axisLabel: { hideOverlap: true, color: resolveToken('--bs-color-fg-muted', '#909399') },
      axisLine: { lineStyle: { color: resolveToken('--bs-color-border-default', '#dcdfe6') } },
    },
    yAxis: {
      type: 'category',
      inverse: true,
      data: data.map((r) => r.label),
      axisLabel: { show: false },
      axisTick: { show: false },
      axisLine: { show: false },
    },
    series: [
      {
        type: 'custom',
        renderItem,
        encode: { x: [1, 2], y: 0 },
        data: data.map((r, i) => ({
          value: [
            i,
            r.start,
            r.end,
            r.item.progress || 0,
            r.item.milestone,
            r.item.status,
            r.item.isCritical ? 1 : 0,
          ],
        })),
      },
    ],
  }
}

function render() {
  if (!chart) return
  chart.setOption(buildOption(), { notMerge: true })
}

function measure() {
  const h = chartWrapEl.value?.clientHeight ?? chartEl.value?.clientHeight ?? 0
  if (h > 0) plotHeight.value = Math.max(h - GRID_TOP - GRID_BOTTOM, 1)
  chart?.resize()
}

function mountChart(el: HTMLDivElement) {
  if (chart) return
  chart = echarts.init(el)
  chart.on('click', (p: any) => {
    const r = rows.value[p.dataIndex]
    if (r) emit('open', r.item)
  })
  measure()
  resizeObserver = new ResizeObserver(() => measure())
  if (chartWrapEl.value) resizeObserver.observe(chartWrapEl.value)
  render()
}

function unmountChart() {
  resizeObserver?.disconnect()
  resizeObserver = null
  chart?.dispose()
  chart = null
}

/* ---------- 左栏宽度拖拽拉伸 ---------- */

const dragging = ref(false)
let dragStartX = 0
let dragStartWidth = DEFAULT_LEFT_WIDTH

function persistWidth() {
  try {
    localStorage.setItem(WIDTH_STORAGE_KEY, String(leftWidth.value))
  } catch {
    /* 存不了不影响本次使用 */
  }
}

function onDragMove(e: PointerEvent) {
  leftWidth.value = clampWidth(dragStartWidth + e.clientX - dragStartX)
}

function endDrag() {
  if (!dragging.value) return
  dragging.value = false
  persistWidth()
  window.removeEventListener('pointermove', onDragMove)
  window.removeEventListener('pointerup', endDrag)
}

function startDrag(e: PointerEvent) {
  e.preventDefault()
  dragging.value = true
  dragStartX = e.clientX
  dragStartWidth = leftWidth.value
  window.addEventListener('pointermove', onDragMove)
  window.addEventListener('pointerup', endDrag)
}

function resetWidth() {
  leftWidth.value = DEFAULT_LEFT_WIDTH
  persistWidth()
}

function onHandleKeydown(e: KeyboardEvent) {
  if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
  e.preventDefault()
  leftWidth.value = clampWidth(leftWidth.value + (e.key === 'ArrowLeft' ? -16 : 16))
  persistWidth()
}

onMounted(() => {
  refreshColors()
  refreshExtraColors()
  if (chartEl.value) mountChart(chartEl.value)
})

watchChartTheme(() => {
  refreshColors()
  refreshExtraColors()
  render()
})

watch(
  chartEl,
  (el, prev) => {
    if (prev) unmountChart()
    if (el) mountChart(el)
  },
  { flush: 'post' },
)

watch(rows, () => render())
watch(leftWidth, () => measure())

onBeforeUnmount(() => {
  endDrag()
  unmountChart()
})
</script>

<template>
  <div class="project-gantt" v-loading="props.loading">
    <div v-if="legendStatuses.length || noDateCount > 0" class="gantt-legend">
      <span v-for="s in legendStatuses" :key="s.value" class="legend-item">
        <i class="legend-dot" :style="{ background: statusColors[s.value] }" />
        {{ t(s.labelKey) }}
      </span>
      <span class="legend-item">
        <i class="legend-dot legend-critical" />
        {{ t('project.center.col.critical') }}
      </span>
      <span class="legend-item">
        <i class="legend-dot legend-today" />
        {{ t('project.center.today') }}
      </span>
      <span v-if="noDateCount > 0" class="gantt-hint">
        {{ t('task.task.ganttNoDate', { count: noDateCount }) }}
      </span>
    </div>
    <div v-if="rows.length" class="gantt-body">
      <div class="gantt-left" :style="{ flex: `0 0 ${leftWidth}px` }">
        <div
          class="gantt-left-body"
          :style="{ paddingTop: `${GRID_TOP}px`, paddingBottom: `${GRID_BOTTOM}px` }"
        >
          <div
            v-for="r in rows"
            :key="r.item.id"
            class="gantt-task-row"
            :class="{ 'gantt-task-sub': r.level > 1 }"
            :style="{ height: `${bandHeight}px`, paddingLeft: `calc(${indentEm(r.level)}em + 10px)` }"
            :title="r.label"
            @click="emit('open', r.item)"
          >
            <span class="gantt-task-text">{{ r.label }}</span>
          </div>
        </div>
      </div>
      <div
        class="gantt-splitter"
        :class="{ 'gantt-splitter-active': dragging }"
        role="separator"
        aria-orientation="vertical"
        tabindex="0"
        :title="t('project.ganttResizeHint')"
        @pointerdown="startDrag"
        @dblclick="resetWidth"
        @keydown="onHandleKeydown"
      />
      <div ref="chartWrapEl" class="gantt-right">
        <div ref="chartEl" class="gantt-chart" />
      </div>
    </div>
    <el-empty v-else-if="!props.loading" :description="t('project.ganttEmpty')" />
  </div>
</template>

<style scoped>
.project-gantt {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  background: var(--bs-color-bg-surface);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  overflow: hidden;
}

.gantt-legend {
  display: flex;
  align-items: center;
  gap: var(--bs-space-3);
  flex-wrap: wrap;
  padding: var(--bs-space-2) var(--bs-space-3);
  border-bottom: 1px solid var(--bs-color-border-subtle);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.legend-item {
  display: inline-flex;
  align-items: center;
  gap: var(--bs-space-1);
}

.legend-dot {
  width: 10px;
  height: 10px;
  border-radius: 2px;
}

.legend-critical {
  background: transparent;
  border: 1.5px solid var(--bs-color-semantic-warning);
}

.legend-today {
  width: 2px;
  height: 12px;
  background: var(--bs-color-semantic-danger);
}

.gantt-hint {
  margin-left: auto;
}

.gantt-body {
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: stretch;
}

.gantt-left {
  min-height: 0;
  border-right: 1px solid var(--bs-color-border-subtle);
  overflow: hidden;
}

.gantt-left-body {
  height: 100%;
  box-sizing: border-box;
  overflow: hidden;
}

.gantt-task-row {
  display: flex;
  align-items: center;
  box-sizing: border-box;
  min-height: 0;
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-default);
  cursor: pointer;
  user-select: none;
}

.gantt-task-row:hover {
  background: var(--bs-color-fill-light);
}

.gantt-task-sub .gantt-task-text {
  color: var(--bs-color-fg-secondary);
}

.gantt-task-text {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  line-height: 1.2;
}

.gantt-splitter {
  flex: 0 0 5px;
  cursor: col-resize;
  background: var(--bs-color-fill-light);
  transition: background var(--bs-motion-fast) var(--bs-motion-curve);
}

.gantt-splitter:hover,
.gantt-splitter-active,
.gantt-splitter:focus-visible {
  background: var(--bs-color-brand-primary-soft);
  outline: none;
}

.gantt-right {
  position: relative;
  flex: 1 1 auto;
  min-width: 0;
  min-height: 0;
}

.gantt-chart {
  position: absolute;
  inset: 0;
}
</style>
