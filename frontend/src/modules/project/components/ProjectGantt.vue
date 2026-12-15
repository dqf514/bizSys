<script setup lang="ts">
/**
 * 项目甘特（B5）：项目任务（甘特行）按起止日期绘制，进度以条内高亮段表达；
 * 里程碑渲染为菱形。颜色取自 --bs-* 语义令牌（canvas 不识别 var()，经 statusColor 解析）。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import * as echarts from 'echarts/core'
import { CustomChart } from 'echarts/charts'
import { DataZoomComponent, GridComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { ProjectTask } from '@/api/types'
import { statusColor, resolveToken, watchChartTheme } from '@/utils/chartTheme'

echarts.use([CustomChart, GridComponent, TooltipComponent, DataZoomComponent, CanvasRenderer])

defineOptions({ name: 'ProjectGantt' })

const props = defineProps<{
  items: ProjectTask[]
  loading?: boolean
}>()

const emit = defineEmits<{
  (e: 'open', item: ProjectTask): void
}>()

const { t } = useI18n()

const DAY = 24 * 3600 * 1000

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

interface GanttRow {
  item: ProjectTask
  start: number
  end: number
  label: string
}

function parseTime(v: string | undefined | null): number {
  if (!v) return NaN
  const ts = new Date(v.replace(' ', 'T')).getTime()
  return Number.isNaN(ts) ? NaN : ts
}

const rows = computed<GanttRow[]>(() => {
  const list: GanttRow[] = []
  for (const it of props.items) {
    const start = parseTime(it.startDate)
    if (Number.isNaN(start)) continue
    let end = parseTime(it.endDate)
    if (Number.isNaN(end) || end < start) end = start + DAY
    const name = it.taskName || it.taskNo || '-'
    list.push({ item: it, start, end, label: it.wbsCode ? `${it.wbsCode} ${name}` : name })
  }
  return list.sort((a, b) => a.start - b.start)
})

const noDateCount = computed(() => props.items.length - rows.value.length)

const legendStatuses = computed(() => {
  const present = new Set<string>(rows.value.map((r) => r.item.status))
  return STATUS_KEYS.filter((s) => present.has(s.value))
})

/**
 * 关键路径 / 今日线 / 前置连线（0.51.0，对齐塑车云脑的 WBS 甘特）。
 *
 * - **关键路径**：条的描边用告警色（橙色），状态色仍然表达进度；
 * - **今日线**：每行画一段细矩形（不新增 series，避免 markLine 在 custom 系列上不生效）；
 * - **前置连线**：在本行的 renderItem 里按 `api.coord` 画折线（不新增 series），
 *   `dependsOn` 既认 WBS 编码也认行 id（模板写编码、手工行可能写 id）。
 */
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
function predecessors(idx: number): GanttRow[] {
  const row = rows.value[idx]
  if (!row) return []
  const keys = String(row.item.dependsOn || '')
    .split(',')
    .map((k) => k.trim())
    .filter(Boolean)
  const out: GanttRow[] = []
  for (const key of keys) {
    const hit = rows.value.find(
      (r, i) => i !== idx && (String(r.item.id) === key || (!!r.item.wbsCode && r.item.wbsCode === key)),
    )
    if (hit) out.push(hit)
  }
  return out
}

const chartEl = ref<HTMLDivElement>()
let chart: echarts.ECharts | null = null
let resizeObserver: ResizeObserver | null = null

/**
 * 里程碑渲染为菱形，普通任务渲染为「底条 + 进度段」双矩形。
 * 进度段宽度按 start→end 的时间比例计算。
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
    const cy = (start[1] ?? 0) - r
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
    grid: { left: 8, right: 36, top: 8, bottom: 8, containLabel: true },
    xAxis: {
      type: 'time',
      axisLabel: { hideOverlap: true, color: resolveToken('--bs-color-fg-muted', '#909399') },
      axisLine: { lineStyle: { color: resolveToken('--bs-color-border-default', '#dcdfe6') } },
    },
    yAxis: {
      type: 'category',
      inverse: true,
      data: data.map((r) => r.label),
      axisLabel: {
        width: 140,
        overflow: 'truncate',
        color: resolveToken('--bs-color-fg-secondary', '#5a6472'),
      },
      axisLine: { lineStyle: { color: resolveToken('--bs-color-border-default', '#dcdfe6') } },
    },
    dataZoom: [
      { type: 'inside', yAxisIndex: 0, filterMode: 'none', zoomOnMouseWheel: false, moveOnMouseWheel: true },
      { type: 'slider', yAxisIndex: 0, filterMode: 'none', width: 14, right: 6, top: 8, bottom: 8 },
    ],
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

function mountChart(el: HTMLDivElement) {
  if (chart) return
  chart = echarts.init(el)
  chart.on('click', (p: any) => {
    const r = rows.value[p.dataIndex]
    if (r) emit('open', r.item)
  })
  resizeObserver = new ResizeObserver(() => chart?.resize())
  resizeObserver.observe(el)
  render()
}

function unmountChart() {
  resizeObserver?.disconnect()
  resizeObserver = null
  chart?.dispose()
  chart = null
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

onBeforeUnmount(() => unmountChart())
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
    <div v-if="rows.length" ref="chartEl" class="gantt-chart" />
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

.gantt-chart {
  flex: 1;
  min-height: 0;
}
</style>
