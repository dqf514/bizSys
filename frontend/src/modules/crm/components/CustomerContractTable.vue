<script setup lang="ts">
import StatusTag from '@/components/common/StatusTag.vue'
import ResponsiveTable from '@/components/common/ResponsiveTable.vue'
import type { ListColumn } from '@/components/list/types'
import type { Contract } from '@/api/types'

defineOptions({ name: 'CustomerContractTable' })

const props = defineProps<{
  rows: Contract[]
  loading: boolean
  formatMoney: (v: number | string | null | undefined) => string
}>()

const emit = defineEmits<{
  (e: 'open', row: Contract): void
}>()

/**
 * 原裸 `el-table` 上的 `sortable`（无 `sortable="custom"`）是**本地排序**，
 * ResponsiveTable 只有 `sortable: 'local'` 才映射回 el-table 的本地排序语义。
 * 原表无 `show-overflow-tooltip` → 逐列显式关掉。
 */
const columns: ListColumn[] = [
  { prop: 'contractNo', labelKey: 'contract.contract.contractNo', width: 150, sortable: 'local', showOverflowTooltip: false },
  { prop: 'name', labelKey: 'contract.contract.name', minWidth: 160, sortable: 'local', showOverflowTooltip: false },
  { prop: 'amount', labelKey: 'contract.contract.amount', width: 120, sortable: 'local', align: 'right', showOverflowTooltip: false },
  { prop: 'status', labelKey: 'common.form.status', width: 110, sortable: 'local', showOverflowTooltip: false },
]

/** 未走专用模板的列按 prop 取原值 —— 与原裸 el-table 默认单元格一致（不补 '-'） */
function rawCell(row: Contract, prop: string): unknown {
  return Reflect.get(row, prop)
}
</script>

<template>
  <ResponsiveTable
    :columns="columns"
    :data="props.rows"
    :loading="props.loading"
    :show-pagination="false"
  >
    <template #cell="{ row, col }">
      <el-button v-if="col.prop === 'contractNo'" link type="primary" @click="emit('open', row)">
        {{ row.contractNo }}
      </el-button>
      <StatusTag v-else-if="col.prop === 'status'" :status="String(row.status)" i18n-prefix="contract.contract.status" />
      <span v-else-if="col.prop === 'amount'">{{ props.formatMoney(row.amount) }}</span>
      <span v-else>{{ rawCell(row, col.prop) }}</span>
    </template>
  </ResponsiveTable>
</template>
