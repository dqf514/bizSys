<script setup lang="ts" generic="T extends object">
/**
 * 响应式列表：桌面用 el-table，窄屏（<768px）自动降级为卡片流。
 *
 * - 卡片模式：第一列作为卡片标题，其余列渲染为「标签：值」行；
 * - 单元格内容统一走 `cell` 具名作用域插槽（参数 { row, col }），
 *   未提供时回落到 prop 原值 —— 这样桌面表格与移动卡片永远同源。
 *
 * **泛型化（P1-73）**：`data: T[]` + 插槽 `row: T`。此前 `row` 退化成 `any`，
 * 是全仓 227 处 `as unknown as` 的根因 —— 后端字段改名 / 删除时 `vue-tsc` 完全抓不到。
 */
import { computed, useSlots } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'
import { useIsMobile } from '@/composables/useIsMobile'
import { columnPrefKey, useColumnSettings } from '@/composables/useColumnSettings'
import ColumnSettings from '@/components/common/ColumnSettings.vue'
import ExtraColumnCells from '@/components/common/ExtraColumnCells'
import type { ListColumn, SortChange } from '@/components/list/types'

const props = withDefaults(
  defineProps<{
    columns: ListColumn[]
    data: T[]
    loading?: boolean
    total?: number
    page?: number
    size?: number
    selectable?: boolean
    rowKey?: string
    height?: string | number
    /** 内嵌表格（详情页页签）可关闭分页条 */
    showPagination?: boolean
  }>(),
  {
    // 注意：Vue 的 Boolean 类型 props 在「未传值」时默认是 false，
    // 不显式给 true 默认值的话分页条永远不会渲染（列表页看不到翻页与总条数）。
    showPagination: true,
  },
)

const emit = defineEmits<{
  (e: 'update:page', v: number): void
  (e: 'update:size', v: number): void
  (e: 'selection-change', rows: T[]): void
  (e: 'row-click', row: T): void
  (e: 'sort-change', payload: SortChange): void
}>()

defineSlots<{
  cell(props: { row: T; col: ListColumn }): unknown
  extraColumns(props: Record<string, never>): unknown
  cardExtra(props: { row: T }): unknown
  cardFooter(props: { row: T }): unknown
}>()

const { t } = useI18n()
const { isMobile } = useIsMobile()
const slots = useSlots()
const extraSlotNodes = computed(() => (slots.extraColumns ? slots.extraColumns() : []))

/**
 * 视图个性化（FB202612160013）：列显隐 + 列宽按用户持久化。
 * 键取当前路由路径（数字段归一），ListTable / LedgerPage 都走本组件 → 全站数据表自动覆盖。
 */
const route = useRoute()
const colSettings = useColumnSettings(computed(() => columnPrefKey(route.path)))
const viewColumns = computed<ListColumn[]>(() => colSettings.apply(props.columns))
/* 模板里解构（顶层 ref 自动解包；嵌套在普通对象里的 ref 不会） */
const {
  state: colState,
  isCustomized: colCustomized,
  toggle: toggleCol,
  setWidth,
  move: moveCol,
  reset: resetCols,
} = colSettings

const titleCol = computed<ListColumn | undefined>(() => viewColumns.value[0])
const detailCols = computed<ListColumn[]>(() => viewColumns.value.slice(1))
/** 桌面翻页条布局（窄屏走紧凑翻页，不用 EP 的翻页条） */
const paginationLayout = 'sizes, prev, pager, next, jumper'

function labelOf(col: ListColumn) {
  return col.labelKey ? t(col.labelKey) : (col.label ?? col.prop)
}

/** 行对象按 prop 取值（T 是业务接口，没有索引签名，这里统一收口成一次断言） */
function cellOf(row: T, prop: string): unknown {
  return (row as Record<string, unknown>)[prop]
}

function rowKeyOf(row: T) {
  return String(cellOf(row, props.rowKey || 'id') ?? '')
}

function onSortChange(payload: { prop: string; order: 'ascending' | 'descending' | null }) {
  const col = props.columns.find((c) => c.prop === payload.prop)
  const sortField = col?.sortable && col.sortable !== 'local' ? col.sortable : undefined
  emit('sort-change', { ...payload, sortField })
}

/** 总页数（窄屏紧凑翻页用） */
const pageCount = computed(() => Math.max(1, Math.ceil((props.total || 0) / (props.size || 20))))

function gotoPage(page: number) {
  const next = Math.min(Math.max(1, page), pageCount.value)
  if (next !== (props.page || 1)) emit('update:page', next)
}
</script>

<template>
  <div class="responsive-table">
    <!-- 桌面：标准表格 -->
    <el-table
      v-if="!isMobile"
      :data="props.data"
      :loading="props.loading"
      :row-key="props.rowKey || 'id'"
      :height="props.height || '100%'"
      size="small"
      class="table"
      @selection-change="(rows: T[]) => emit('selection-change', rows)"
      @row-click="(row: T) => emit('row-click', row)"
      @sort-change="onSortChange"
    >
      <el-table-column v-if="props.selectable" type="selection" width="40" fixed="left" />
      <el-table-column
        v-for="col in viewColumns"
        :key="col.prop"
        :prop="col.prop"
        :label="labelOf(col)"
        :width="col.width"
        :min-width="col.minWidth || 100"
        :fixed="col.fixed"
        :align="col.align"
        :sortable="col.sortable === 'local' ? true : col.sortable ? 'custom' : false"
        :show-overflow-tooltip="col.showOverflowTooltip ?? true"
      >
        <template #default="{ row }">
          <slot name="cell" :row="row as T" :col="col">{{ cellOf(row as T, col.prop) ?? '-' }}</slot>
        </template>
      </el-table-column>
      <slot name="extraColumns" />
    </el-table>

    <!-- 移动：卡片流 -->
    <div v-else v-loading="props.loading" class="card-list">
      <el-empty v-if="!props.data.length" :description="t('common.table.empty')" />
      <article
        v-for="row in props.data"
        :key="rowKeyOf(row)"
        class="card-item"
        role="button"
        tabindex="0"
        @click="emit('row-click', row)"
        @keydown.enter.prevent="emit('row-click', row)"
        @keydown.space.prevent="emit('row-click', row)"
      >
        <div v-if="titleCol" class="card-item-head">
          <span class="card-item-title">
            <slot name="cell" :row="row" :col="titleCol">{{ cellOf(row, titleCol.prop) ?? '-' }}</slot>
          </span>
          <slot name="cardExtra" :row="row" />
        </div>
        <div class="card-item-body">
          <div v-for="col in detailCols" :key="col.prop" class="card-item-row">
            <span class="card-item-label">{{ labelOf(col) }}</span>
            <span class="card-item-value">
              <slot name="cell" :row="row" :col="col">{{ cellOf(row, col.prop) ?? '-' }}</slot>
            </span>
          </div>
        </div>
        <template v-if="$slots.cardFooter">
          <slot name="cardFooter" :row="row" />
        </template>
        <ExtraColumnCells
          v-else-if="extraSlotNodes.length"
          :nodes="extraSlotNodes"
          :row="(row as Record<string, unknown>)"
          class="card-extra-footer"
          @click.stop
          @keydown.enter.stop
          @keydown.space.stop
        />
      </article>
    </div>

    <div v-if="props.showPagination" class="table-pagination">
      <span class="total-text">{{ t('common.table.total', { total: props.total ?? 0 }) }}</span>
      <div class="pager-tools">
        <!-- 视图个性化：列显隐 + 列宽（按用户持久化，全站数据表通用） -->
        <ColumnSettings
          :columns="props.columns"
          :state="colState"
          :is-customized="colCustomized"
          @toggle="toggleCol"
          @set-width="setWidth"
          @move="(prop: string, delta: number) => moveCol(prop, delta, props.columns.map((c) => c.prop))"
          @reset="resetCols"
        />
        <!-- 窄屏：紧凑翻页（EP 的翻页条在窄屏会折成三行，把卡片列表区挤没） -->
        <div v-if="isMobile" class="pager-compact">
          <el-button
            size="small"
            :disabled="(props.page || 1) <= 1"
            @click="gotoPage((props.page || 1) - 1)"
          >
            {{ t('common.table.prev') }}
          </el-button>
          <span class="pager-info">{{ t('common.table.pageOf', { page: props.page || 1, total: pageCount }) }}</span>
          <el-button
            size="small"
            :disabled="(props.page || 1) >= pageCount"
            @click="gotoPage((props.page || 1) + 1)"
          >
            {{ t('common.table.next') }}
          </el-button>
        </div>
        <el-pagination
          v-else
          :current-page="props.page || 1"
          :page-size="props.size || 20"
          :total="props.total || 0"
          :page-sizes="[10, 20, 50, 100]"
          :layout="paginationLayout"
          background
          @current-change="emit('update:page', $event)"
          @size-change="emit('update:size', $event)"
        />
      </div>
    </div>
  </div>
</template>

<style scoped>
.responsive-table {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  background: var(--bs-color-bg-surface);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  overflow: hidden;
}

.table {
  flex: 1;
  min-height: 0;
}

.card-list {
  flex: 1;
  min-height: 260px;
  overflow-y: auto;
  padding: var(--bs-space-2);
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}

.card-item {
  padding: var(--bs-space-3);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}

.card-extra-footer {
  margin-top: var(--bs-space-1);
  padding-top: var(--bs-space-2);
  border-top: 1px dashed var(--bs-color-border-subtle);
}

.card-extra-footer :deep(.card-extra-cols) {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-1);
}

.card-extra-footer :deep(.card-extra-cols .el-button) {
  min-width: 32px;
  min-height: 32px;
}

.card-item-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
}

.card-item-title {
  font-weight: 600;
  color: var(--bs-color-fg-default);
  min-width: 0;
  word-break: break-all;
}

.card-item-body {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-1);
}

.card-item-row {
  display: flex;
  gap: var(--bs-space-3);
  align-items: baseline;
}

.card-item-label {
  flex: none;
  width: 84px;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.card-item-value {
  flex: 1;
  min-width: 0;
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-default);
  word-break: break-all;
}

.table-pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-3);
  padding: var(--bs-space-2) calc(var(--bs-space-5) + 48px + var(--bs-space-2)) var(--bs-space-2) var(--bs-space-3);
  border-top: 1px solid var(--bs-color-border-subtle);
  background: var(--bs-color-bg-surface);
  flex-shrink: 0;
}

.total-text {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
  white-space: nowrap;
}

.pager-tools {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
}

/* 窄屏紧凑翻页：上一页 / 第 X 页共 N 页 / 下一页 */
.pager-compact {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
}

.pager-info {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
  white-space: nowrap;
}

@media (max-width: 767px) {
  .responsive-table {
    min-height: 380px;
  }

  /* 关联面板悬浮钮在右下角（related-fab right:8px），分页条右侧让位并允许换行 */
  .table-pagination {
    flex-wrap: wrap;
    row-gap: var(--bs-space-1);
    padding-left: var(--bs-space-3);
    padding-right: calc(var(--bs-space-5) + 48px + var(--bs-space-2));
  }
}

/* ---- SAP Fiori 网格表格（0.63.0）：无斑马纹、发丝线行分隔、表头微底中粗、等宽数字 ---- */
:deep(.el-table) {
  --el-table-row-hover-bg-color: var(--bs-color-fill-hover);
  --el-table-header-bg-color: var(--bs-color-fill-light);
  --el-table-border-color: var(--bs-color-border-subtle);
  --el-table-text-color: var(--bs-color-fg-default);
  --el-table-header-text-color: var(--bs-color-fg-secondary);
  font-size: var(--bs-density-font-size);
  /* 数字等宽对齐：ERP 数据列右向对齐不跳动 */
  font-variant-numeric: tabular-nums;
}

/* 表头：微底 + 中粗 + 次级色 + 底部分隔线（比行分隔重一级，锚定列） */
:deep(.el-table th.el-table__cell) {
  height: var(--bs-density-table-header-height);
  padding: 0;
  background-color: var(--bs-color-fill-light);
  border-bottom: 1px solid var(--bs-color-border-default);
  font-weight: 600;
  color: var(--bs-color-fg-secondary);
}

/* 行：发丝线分隔（无竖线、无斑马纹），密度令牌驱动行高 */
:deep(.el-table td.el-table__cell) {
  height: var(--bs-density-table-row-height);
  padding: 0;
  border-bottom: 1px solid var(--bs-color-border-subtle);
}

/* 去掉 el-table 的底部/外沿残留线（border 属性已不传，这里清掉默认伪元素线） */
:deep(.el-table__inner-wrapper::before),
:deep(.el-table::before) {
  display: none;
}

/* 行悬停 + 选中：悬停用 fill-hover，选中/当前行用主色 soft 底 */
:deep(.el-table__body tr:hover > td.el-table__cell) {
  background-color: var(--bs-color-fill-hover);
}

:deep(.el-table__body tr.current-row > td.el-table__cell),
:deep(.el-table__body tr.selected-row > td.el-table__cell) {
  background-color: var(--bs-color-brand-primary-soft);
}

/* 固定列阴影收敛为细线（Fiori 平而精，不用重投影分隔固定列） */
:deep(.el-table-fixed-column--left.is-first-column::before),
:deep(.el-table-fixed-column--right.is-first-column::before) {
  box-shadow: none;
  border-right: 1px solid var(--bs-color-border-subtle);
}
:deep(.el-table-fixed-column--right.is-first-column::before) {
  border-right: none;
  border-left: 1px solid var(--bs-color-border-subtle);
}
</style>
