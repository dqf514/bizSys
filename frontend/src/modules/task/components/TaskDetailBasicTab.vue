<script setup lang="ts">
/** 任务详情「基本信息」页签：只读 el-descriptions 展示。 */
import { useI18n } from 'vue-i18n'
import { useIsMobile } from '@/composables/useIsMobile'
import type { Task } from '@/api/types'

defineOptions({ name: 'TaskDetailBasicTab' })

defineProps<{
  detail: Task
}>()

const { t } = useI18n()
const { isMobile } = useIsMobile()
</script>

<template>
  <el-descriptions :column="isMobile ? 1 : 2" border>
    <el-descriptions-item :label="t('task.task.taskNo')">{{ detail.taskNo || '-' }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.task.taskName')">{{ detail.taskName }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.task.taskType')">{{ detail.taskTypeLabel || detail.taskType }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.task.customerName')">{{ detail.customerName || '-' }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.task.contractNo')">{{ detail.contractNo || '-' }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.task.bizBlock')">{{ detail.bizBlockLabel || detail.bizBlock || '-' }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.task.deptName')">{{ detail.deptName || '-' }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.task.ownerName')">{{ detail.ownerName || '-' }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.task.receiver')">{{ detail.receiver || '-' }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.task.receiverUnit')">{{ detail.receiverUnit || '-' }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.task.planFinishDate')">{{ detail.planFinishDate || '-' }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.task.partySystem')">{{ detail.partySystem || '-' }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.process.planStartDate')">{{ detail.planStartDate || '-' }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.process.durationHours')">{{ detail.durationHours || 0 }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.process.priority')">{{ detail.priority || 5 }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.process.roleGroup')">
      {{ detail.roleGroupText || detail.roleGroup || '-' }}
    </el-descriptions-item>
    <el-descriptions-item :label="t('task.process.current')">
      {{ detail.processStage || '-' }}
    </el-descriptions-item>
    <el-descriptions-item :label="t('task.process.progress')">{{ detail.progress || 0 }}%</el-descriptions-item>
    <el-descriptions-item :label="t('task.process.meshCount')">{{ detail.meshCount ?? '-' }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.process.solver')">{{ detail.solver || '-' }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.process.computeResource')">{{ detail.computeResource || '-' }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.process.computeCores')">{{ detail.computeCores || 0 }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.process.computeNodes')">{{ detail.computeNodes || 0 }}</el-descriptions-item>
    <el-descriptions-item :label="t('task.task.content')" :span="isMobile ? 1 : 2">{{ detail.content || '-' }}</el-descriptions-item>
  </el-descriptions>
</template>
