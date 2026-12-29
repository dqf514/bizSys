<script setup lang="ts">
import { ref, toRef } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import StatusTag from '@/components/common/StatusTag.vue'
import TaskProcessPanel from './TaskProcessPanel.vue'
import TaskDetailBasicTab from './TaskDetailBasicTab.vue'
import TaskDetailItemsTab from './TaskDetailItemsTab.vue'
import TaskDetailSamplesTab from './TaskDetailSamplesTab.vue'
import TaskDetailReportsTab from './TaskDetailReportsTab.vue'
import TaskDetailProgressTab from './TaskDetailProgressTab.vue'
import TaskDetailLogsTab from './TaskDetailLogsTab.vue'
import TaskDetailFlowTab from './TaskDetailFlowTab.vue'
import SubcontractPanel from './SubcontractPanel.vue'
import { useTaskDetail } from '../composables/useTaskDetail'
import { deleteTask, taskAction, type TaskAction } from '@/api/task'
import type { Task, TaskStatus } from '@/api/types'

defineOptions({ name: 'TaskDetailPanel' })

const props = defineProps<{
  taskId: number
}>()

const emit = defineEmits<{
  /** 任何数据变更（状态操作/条目/样品/删除）后触发，供外部刷新列表 */
  (e: 'changed'): void
  /** 任务被删除后触发，供外部关闭抽屉或返回列表 */
  (e: 'removed'): void
  /** 详情加载完成后抛出任务数据，供外部渲染标题等 */
  (e: 'loaded', task: Task): void
}>()

const { t } = useI18n()
const router = useRouter()

const {
  detail,
  items,
  samples,
  logs,
  reports,
  reportsTotal,
  reportsLoading,
  loading,
  activeTab,
  status,
  canMaintainItems,
  canMaintainSamples,
  isDraft,
  canEdit,
  progressLogs,
  progressLoading,
  load,
  loadReports,
  loadProgress,
} = useTaskDetail(toRef(props, 'taskId'), (task) => emit('loaded', task))

/* ---------- 状态机操作（自 TaskList 迁移） ---------- */
const actionLoading = ref(false)

function availableActions(s: TaskStatus | ''): { action: TaskAction; labelKey: string; type: string }[] {
  const map: Record<string, { action: TaskAction; labelKey: string; type: string }[]> = {
    draft: [{ action: 'submit', labelKey: 'task.task.submit', type: 'warning' }],
    rejected: [{ action: 'submit', labelKey: 'task.task.submit', type: 'warning' }],
    in_progress: [{ action: 'finish', labelKey: 'task.task.finish', type: 'success' }],
  }
  const actions = [...(map[s] ?? [])]
  // 非终态均可停止（settled/stopped 除外）
  if (s && s !== 'settled' && s !== 'stopped') {
    actions.push({ action: 'stop', labelKey: 'task.task.stop', type: 'danger' })
  }
  return actions
}

async function doAction(action: TaskAction) {
  if (!detail.value) return
  const confirmMap: Record<string, string> = {
    submit: t('task.task.submitConfirm'),
    stop: t('task.task.stopConfirm'),
    finish: t('task.task.finishConfirm'),
  }
  const msg = confirmMap[action]
  if (msg) {
    try {
      await ElMessageBox.confirm(msg, t('common.action.confirm'), { type: 'warning' })
    } catch {
      return
    }
  }
  actionLoading.value = true
  try {
    await taskAction(detail.value.id, action)
    ElMessage.success(t('common.message.submitSuccess'))
    await load()
    emit('changed')
  } catch {
    /* http notifies */
  } finally {
    actionLoading.value = false
  }
}

function openEdit() {
  if (!detail.value) return
  router.push(`/task/tasks/${detail.value.id}/edit`)
}

async function removeTask() {
  if (!detail.value) return
  try {
    await ElMessageBox.confirm(t('common.message.deleteConfirm'), t('common.action.confirm'), { type: 'warning' })
  } catch {
    return
  }
  try {
    await deleteTask(detail.value.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    emit('changed')
    emit('removed')
  } catch {
    /* http notifies */
  }
}

/** 页签内增删改完成 → 刷新任务详情并通知外部列表（顺序与拆分前一致：先 load 再 changed） */
function onTabReload() {
  void load()
  emit('changed')
}

function onReportUploaded() {
  void loadReports()
  void load()
  emit('changed')
}
</script>

<template>
  <div class="task-detail-panel" v-loading="loading">
    <div v-if="detail" class="panel-toolbar">
      <div class="panel-status">
        <StatusTag :status="detail.status" i18n-prefix="task.task.status" />
        <StatusTag
          v-if="detail.settleStatus === 'invoiced' || detail.settleStatus === 'paid'"
          :status="String(detail.settleStatus)"
          i18n-prefix="finance.settlement.status"
        />
      </div>
      <div class="panel-actions">
        <el-button
          v-for="a in availableActions(detail.status)"
          :key="a.action"
          v-permission="a.action === 'submit' ? 'task:assign' : 'task:edit'"
          size="small"
          :type="a.type as any"
          :loading="actionLoading"
          @click="doAction(a.action)"
        >
          {{ t(a.labelKey) }}
        </el-button>
        <el-button v-if="canEdit" v-permission="'task:edit'" size="small" @click="openEdit">
          {{ t('common.action.edit') }}
        </el-button>
        <el-button v-if="isDraft" v-permission="'task:edit'" size="small" type="danger" plain @click="removeTask">
          {{ t('common.action.delete') }}
        </el-button>
      </div>
    </div>

    <el-tabs v-model="activeTab">
      <el-tab-pane :label="t('task.task.tabBasic')" name="basic">
        <TaskDetailBasicTab v-if="detail" :detail="detail" />
      </el-tab-pane>

      <el-tab-pane name="items">
        <template #label>
          {{ t('task.task.tabItems') }}
          <span v-if="items.length" class="bs-tab-count">({{ items.length }})</span>
        </template>
        <TaskDetailItemsTab
          :task-id="taskId"
          :items="items"
          :can-maintain-items="canMaintainItems"
          :is-draft="isDraft"
          @reload="onTabReload"
        />
      </el-tab-pane>

      <el-tab-pane name="samples">
        <template #label>
          {{ t('task.task.tabSamples') }}
          <span v-if="samples.length" class="bs-tab-count">({{ samples.length }})</span>
        </template>
        <TaskDetailSamplesTab
          :task-id="taskId"
          :samples="samples"
          :can-maintain-samples="canMaintainSamples"
          :is-draft="isDraft"
          @reload="onTabReload"
        />
      </el-tab-pane>

      <el-tab-pane name="reports">
        <template #label>
          {{ t('task.task.tabReports') }}
          <span v-if="reportsTotal" class="bs-tab-count">({{ reportsTotal }})</span>
        </template>
        <TaskDetailReportsTab
          :task-id="taskId"
          :reports="reports"
          :loading="reportsLoading"
          @uploaded="onReportUploaded"
        />
      </el-tab-pane>

      <el-tab-pane name="progress">
        <template #label>
          {{ t('ai.taskPhoto.tab') }}
          <span v-if="progressLogs.length" class="bs-tab-count">({{ progressLogs.length }})</span>
        </template>
        <TaskDetailProgressTab
          :task-id="taskId"
          :logs="progressLogs"
          :loading="progressLoading"
          :status="status"
          @reload="loadProgress"
        />
      </el-tab-pane>

      <el-tab-pane name="logs">
        <template #label>
          {{ t('task.task.tabLogs') }}
          <span v-if="logs.length" class="bs-tab-count">({{ logs.length }})</span>
        </template>
        <TaskDetailLogsTab :logs="logs" />
      </el-tab-pane>

      <el-tab-pane v-if="detail?.flow" :label="t('task.task.tabFlow')" name="flow">
        <TaskDetailFlowTab v-if="detail?.flow" :flow="detail.flow" />
      </el-tab-pane>

      <!-- B5：工序流转 / 七维分配 / 全过程追溯 / 操作流程图 -->
      <el-tab-pane name="process">
        <template #label>
          {{ t('task.process.title') }}
        </template>
        <TaskProcessPanel :task-id="taskId" @changed="load" />
      </el-tab-pane>
        <el-tab-pane :label="t('task.task.subcontractTab')" name="subcontract" lazy>
          <SubcontractPanel :task-id="taskId" :samples="samples" />
        </el-tab-pane>
    </el-tabs>
  </div>
</template>

<style scoped>
.task-detail-panel {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
  min-height: 0;
}

.panel-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
}

.panel-status {
  display: inline-flex;
  align-items: center;
  gap: var(--bs-space-1);
}

.panel-actions {
  display: flex;
  align-items: center;
  gap: var(--bs-space-1);
  flex-wrap: wrap;
}
</style>
