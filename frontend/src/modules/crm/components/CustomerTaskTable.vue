<script setup lang="ts">
import StatusTag from '@/components/common/StatusTag.vue'
import ResponsiveTable from '@/components/common/ResponsiveTable.vue'
import type { ListColumn } from '@/components/list/types'
import type { Task } from '@/api/types'

defineOptions({ name: 'CustomerTaskTable' })

const props = defineProps<{
  rows: Task[]
  loading: boolean
}>()

const emit = defineEmits<{
  (e: 'open', row: Task): void
}>()

/** `sortable: 'local'` 保持原裸表的本地排序；原表无 `show-overflow-tooltip` → 逐列显式关掉 */
const columns: ListColumn[] = [
  { prop: 'taskNo', labelKey: 'task.task.taskNo', width: 150, sortable: 'local', showOverflowTooltip: false },
  { prop: 'taskName', labelKey: 'task.task.taskName', minWidth: 160, sortable: 'local', showOverflowTooltip: false },
  { prop: 'status', labelKey: 'common.form.status', width: 110, sortable: 'local', showOverflowTooltip: false },
]

/** 未走专用模板的列按 prop 取原值 —— 与原裸 el-table 默认单元格一致（不补 '-'） */
function rawCell(row: Task, prop: string): unknown {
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
      <el-button v-if="col.prop === 'taskNo'" link type="primary" @click="emit('open', row)">
        {{ row.taskNo }}
      </el-button>
      <StatusTag v-else-if="col.prop === 'status'" :status="String(row.status)" i18n-prefix="task.task.status" />
      <span v-else>{{ rawCell(row, col.prop) }}</span>
    </template>
  </ResponsiveTable>
</template>
