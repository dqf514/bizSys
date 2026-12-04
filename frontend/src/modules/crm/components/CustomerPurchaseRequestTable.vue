<script setup lang="ts">
import StatusTag from '@/components/common/StatusTag.vue'
import ResponsiveTable from '@/components/common/ResponsiveTable.vue'
import type { ListColumn } from '@/components/list/types'
import type { PartnerProcurement } from '@/api/types'

defineOptions({ name: 'CustomerPurchaseRequestTable' })

type Row = PartnerProcurement['requests'][number]

const props = defineProps<{
  rows: Row[]
}>()

const emit = defineEmits<{
  (e: 'open', id: number): void
}>()

/** 原表无 `show-overflow-tooltip`，ResponsiveTable 默认开启 → 逐列显式关掉 */
const columns: ListColumn[] = [
  { prop: 'requestNo', labelKey: 'procurement.request.requestNo', width: 150, showOverflowTooltip: false },
  { prop: 'title', labelKey: 'procurement.request.requestTitle', minWidth: 150, showOverflowTooltip: false },
  { prop: 'status', labelKey: 'common.form.status', width: 110, showOverflowTooltip: false },
  { prop: 'createTime', labelKey: 'procurement.contract.createTime', width: 160, showOverflowTooltip: false },
]

/** 未走专用模板的列按 prop 取原值 —— 与原裸 el-table 默认单元格一致（不补 '-'） */
function rawCell(row: Row, prop: string): unknown {
  return Reflect.get(row, prop)
}
</script>

<template>
  <ResponsiveTable :columns="columns" :data="props.rows" :show-pagination="false">
    <template #cell="{ row, col }">
      <el-button v-if="col.prop === 'requestNo'" link type="primary" @click="emit('open', row.id)">
        {{ row.requestNo || '-' }}
      </el-button>
      <StatusTag v-else-if="col.prop === 'status'" :status="String(row.status)" i18n-prefix="common.status" />
      <span v-else>{{ rawCell(row, col.prop) }}</span>
    </template>
  </ResponsiveTable>
</template>
