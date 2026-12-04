<script setup lang="ts">
import StatusTag from '@/components/common/StatusTag.vue'
import ResponsiveTable from '@/components/common/ResponsiveTable.vue'
import type { ListColumn } from '@/components/list/types'
import type { PartnerProcurement } from '@/api/types'

defineOptions({ name: 'CustomerPurchaseContractTable' })

type Row = PartnerProcurement['contracts'][number]

const props = defineProps<{
  rows: Row[]
  formatMoney: (v: number | string | null | undefined) => string
}>()

const emit = defineEmits<{
  (e: 'open', id: number): void
}>()

/**
 * 列定义与原裸 `el-table` 一一对应：
 * 原表只有 `contractNo` / `amount` / `status` 三列带模板，其余走 el-table 默认取值；
 * 原表**没有**任何 `show-overflow-tooltip`，而 ResponsiveTable 默认开启，故逐列显式关掉。
 */
const columns: ListColumn[] = [
  { prop: 'contractNo', labelKey: 'procurement.contract.contractNo', width: 150, showOverflowTooltip: false },
  { prop: 'name', labelKey: 'procurement.contract.name', minWidth: 150, showOverflowTooltip: false },
  { prop: 'amount', labelKey: 'procurement.contract.amount', width: 110, align: 'right', showOverflowTooltip: false },
  { prop: 'status', labelKey: 'common.form.status', width: 110, showOverflowTooltip: false },
  { prop: 'signDate', labelKey: 'procurement.contract.signDate', width: 110, showOverflowTooltip: false },
]

/** 未走专用模板的列按 prop 取原值 —— 与原裸 el-table 默认单元格一致（不补 '-'） */
function rawCell(row: Row, prop: string): unknown {
  return Reflect.get(row, prop)
}
</script>

<template>
  <ResponsiveTable :columns="columns" :data="props.rows" :show-pagination="false">
    <template #cell="{ row, col }">
      <el-button v-if="col.prop === 'contractNo'" link type="primary" @click="emit('open', row.id)">
        {{ row.contractNo || '-' }}
      </el-button>
      <StatusTag v-else-if="col.prop === 'status'" :status="String(row.status)" i18n-prefix="common.status" />
      <span v-else-if="col.prop === 'amount'">{{ props.formatMoney(row.amount) }}</span>
      <span v-else>{{ rawCell(row, col.prop) }}</span>
    </template>
  </ResponsiveTable>
</template>
