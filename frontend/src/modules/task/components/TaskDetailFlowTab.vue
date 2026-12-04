<script setup lang="ts">
/** 任务详情「审批流程」页签：流程摘要 + 审批时间线（只读）。 */
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import StatusTag from '@/components/common/StatusTag.vue'
import ApprovalTimeline from '@/components/approval/ApprovalTimeline.vue'
import { useIsMobile } from '@/composables/useIsMobile'
import type { TaskFlowInfo } from '@/api/types'

defineOptions({ name: 'TaskDetailFlowTab' })

defineProps<{
  flow: TaskFlowInfo
}>()

const { t } = useI18n()
const { isMobile } = useIsMobile()
const router = useRouter()

function gotoFlowCenter() {
  router.push('/approval')
}
</script>

<template>
  <div class="tab-toolbar">
    <el-button size="small" type="primary" plain @click="gotoFlowCenter">
      {{ t('task.task.flowGoto') }}
    </el-button>
  </div>
  <el-descriptions :column="isMobile ? 1 : 2" border size="small" class="flow-summary">
    <el-descriptions-item :label="t('task.task.flowDefinition')">
      {{ flow.definitionCode || '-' }}
    </el-descriptions-item>
    <el-descriptions-item :label="t('task.task.flowStatus')">
      <StatusTag :status="String(flow.status)" i18n-prefix="approval.approval.status" />
    </el-descriptions-item>
  </el-descriptions>
  <ApprovalTimeline :records="flow.timeline ?? []" />
</template>

<style scoped>
.tab-toolbar {
  display: flex;
  justify-content: flex-end;
  margin-bottom: var(--bs-space-2);
}

.flow-summary {
  margin-bottom: var(--bs-space-3);
}
</style>
