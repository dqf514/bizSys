<script lang="ts">
// 类型再导出必须放在普通 <script> 里：<script setup>（尤其带 generic）不允许 export 声明
export type { ListColumn, SortChange } from '@/components/list/types'
</script>

<script setup lang="ts" generic="T extends object">
import { computed } from 'vue'
import ResponsiveTable from '@/components/common/ResponsiveTable.vue'
import type { ListColumn, SortChange } from './types'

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
    // 与 ResponsiveTable 保持一致：分页条默认显示（Boolean prop 未传值默认为 false）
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

/**
 * 保证至少有一列是弹性列。
 *
 * Element Plus 的 `el-table` 只拉伸「没有固定 width」的列
 * （table-layout: flexColumns = columns.filter(c => !isNumber(c.width))）；
 * 一旦所有列都写了固定 width，表格宽度 = 列宽之和，内容区右侧会留出大片空白，
 * 与其他板块「表格占满内容区」的观感不一致。这里把最后一列改成弹性列兜底。
 */
const tableColumns = computed<ListColumn[]>(() => {
  const cols = props.columns
  if (!cols.length) return cols
  if (cols.some((c) => c.width === undefined)) return cols
  return cols.map((c, i) =>
    i === cols.length - 1 ? { ...c, width: undefined, minWidth: c.minWidth ?? c.width ?? 100 } : c,
  )
})

/** 列 formatter 的形参类型是 Record<string, unknown>，这里统一收口成一次断言 */
function formatCell(col: ListColumn, row: T): string {
  return col.formatter ? col.formatter(row as Record<string, unknown>) : ''
}

function rawCell(row: T, prop: string): unknown {
  return (row as Record<string, unknown>)[prop]
}
</script>

<template>
  <!-- 桌面表格 / 移动卡片由 ResponsiveTable 内部按断点切换 -->
  <ResponsiveTable
    :columns="tableColumns"
    :data="props.data"
    :loading="props.loading"
    :total="props.total"
    :page="props.page"
    :size="props.size"
    :selectable="props.selectable"
    :row-key="props.rowKey"
    :height="props.height"
    :show-pagination="props.showPagination"
    @update:page="emit('update:page', $event)"
    @update:size="emit('update:size', $event)"
    @selection-change="emit('selection-change', $event)"
    @row-click="emit('row-click', $event)"
    @sort-change="emit('sort-change', $event)"
  >
    <template #cell="{ row, col }">
      <slot :name="col.slot || col.prop" :row="row">
        <span>{{ col.formatter ? formatCell(col, row) : (rawCell(row, col.prop) ?? '-') }}</span>
      </slot>
    </template>
    <template v-if="$slots.extraColumns" #extraColumns>
      <slot name="extraColumns" />
    </template>
    <template v-if="$slots.cardExtra" #cardExtra="{ row }">
      <slot name="cardExtra" :row="row" />
    </template>
    <template v-if="$slots.cardFooter" #cardFooter="{ row }">
      <slot name="cardFooter" :row="row" />
    </template>
  </ResponsiveTable>
</template>
