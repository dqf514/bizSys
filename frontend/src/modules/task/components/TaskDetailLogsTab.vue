<script setup lang="ts">
/** 任务详情「出入库日志」页签：样品出入库流水（只读）。 */
import { useI18n } from 'vue-i18n'
import type { TaskLog } from '@/api/types'

defineOptions({ name: 'TaskDetailLogsTab' })

defineProps<{
  logs: TaskLog[]
}>()

const { t } = useI18n()

function logActionLabel(action: string) {
  if (action === 'in') return t('task.task.logActionIn')
  if (action === 'out') return t('task.task.logActionOut')
  return action || '-'
}
</script>

<template>
  <el-table :data="logs" border stripe size="small">
    <el-table-column :label="t('task.task.logSampleNo')" prop="sampleNo" width="150" sortable />
    <el-table-column :label="t('task.task.logAction')" width="100">
      <template #default="{ row }">{{ logActionLabel(String(row.action)) }}</template>
    </el-table-column>
    <el-table-column :label="t('task.task.logOperator')" prop="operatorName" width="120" sortable />
    <el-table-column :label="t('task.task.logTime')" prop="createTime" width="160" sortable />
    <el-table-column :label="t('task.task.logRemark')" prop="remark" min-width="180" />
  </el-table>
</template>
