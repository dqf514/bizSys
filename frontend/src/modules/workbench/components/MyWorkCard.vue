<script setup lang="ts">
/**
 * 「我今天要做的」（N4 / 0.43.0）。
 *
 * 四段聚合来自 `GET /workbench/my-work`：审批待办 / 我负责的任务 / 指派给我的工单 /
 * 待我处理的检验。**无权限的段服务端不返回**，这里只渲染收到的段；每行带服务端下发的
 * `link`，点击直接跳具体单据（审批 `?instanceId=`、任务 `/task/tasks/:id`、台账 `?id=`）。
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import WidgetShell from './WidgetShell.vue'
import { getMyWork } from '@/api/workbench'
import type {
  MyWork,
  MyWorkApprovalItem,
  MyWorkInspectionItem,
  MyWorkOrderItem,
  MyWorkSection,
  MyWorkTaskItem,
} from '@/api/types'

defineOptions({ name: 'MyWorkCard' })

const { t } = useI18n()
const router = useRouter()

const data = ref<MyWork | null>(null)
const loading = ref(false)

const sections = computed<MyWorkSection[]>(() => data.value?.sections ?? [])
const total = computed(() => data.value?.total ?? 0)

async function load() {
  loading.value = true
  try {
    data.value = await getMyWork()
  } catch {
    data.value = null
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void load()
})

/** 每行的主标题（单号 / 标题列） */
function primary(section: MyWorkSection, item: MyWorkSection['items'][number]): string {
  if (section.key === 'approval') return (item as MyWorkApprovalItem).title
  if (section.key === 'task') return (item as MyWorkTaskItem).taskName
  if (section.key === 'workOrder') return (item as MyWorkOrderItem).workOrderNo
  return (item as MyWorkInspectionItem).inspectionNo
}

/** 每行的次要信息（节点 / 计划完成日 / 零件号 / 来源） */
function secondary(section: MyWorkSection, item: MyWorkSection['items'][number]): string {
  if (section.key === 'approval') return (item as MyWorkApprovalItem).nodeName
  if (section.key === 'task') {
    const row = item as MyWorkTaskItem
    return row.planFinishDate ? `${row.taskNo} · ${row.planFinishDate}` : row.taskNo
  }
  if (section.key === 'workOrder') {
    const row = item as MyWorkOrderItem
    return [row.projectNo, row.partNo].filter(Boolean).join(' · ')
  }
  const row = item as MyWorkInspectionItem
  return [row.inspectionType, row.partNo].filter(Boolean).join(' · ')
}

function statusText(section: MyWorkSection, item: MyWorkSection['items'][number]): string {
  if (section.key === 'workOrder') return (item as MyWorkOrderItem).statusText
  if (section.key === 'inspection') return (item as MyWorkInspectionItem).statusText
  return ''
}

function isOverdue(section: MyWorkSection, item: MyWorkSection['items'][number]): boolean {
  return section.key === 'task' && (item as MyWorkTaskItem).overdue
}

function rowKey(section: MyWorkSection, item: MyWorkSection['items'][number], index: number): string {
  const id = (item as { id?: number; taskId?: number }).id ?? (item as { taskId?: number }).taskId
  return `${section.key}-${id ?? index}`
}
</script>

<template>
  <WidgetShell :title="t('workbench.myWork.title')" :badge="total" :loading="loading">
    <template #actions>
      <el-button link type="primary" size="small" @click="load()">
        {{ t('common.action.refresh') }}
      </el-button>
    </template>

    <div v-if="!sections.length && !loading" class="empty">{{ t('workbench.myWork.empty') }}</div>

    <div v-for="section in sections" :key="section.key" class="section">
      <div class="section-head">
        <span class="section-title">{{ t(`workbench.myWork.section.${section.key}`) }}</span>
        <span class="section-count">{{ section.count }}</span>
      </div>

      <div v-if="!section.items.length" class="section-empty">
        {{ t('workbench.myWork.sectionEmpty') }}
      </div>

      <ul v-else class="row-list">
        <li
          v-for="(item, index) in section.items"
          :key="rowKey(section, item, index)"
          class="row"
          @click="router.push(item.link)"
        >
          <span class="row-primary">{{ primary(section, item) }}</span>
          <span class="row-secondary">{{ secondary(section, item) }}</span>
          <el-tag v-if="isOverdue(section, item)" type="danger" size="small" effect="plain" round>
            {{ t('workbench.myWork.overdue') }}
          </el-tag>
          <el-tag v-else-if="statusText(section, item)" size="small" effect="light" round>
            {{ statusText(section, item) }}
          </el-tag>
        </li>
      </ul>
    </div>
  </WidgetShell>
</template>

<style scoped>
.empty {
  padding: var(--bs-space-5) 0;
  text-align: center;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
}

.section + .section {
  margin-top: var(--bs-space-3);
  padding-top: var(--bs-space-3);
  border-top: 1px solid var(--bs-color-border-subtle);
}

.section-head {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  margin-bottom: var(--bs-space-1);
}

.section-title {
  font-size: var(--bs-typography-font-size-sm);
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.section-count {
  min-width: 18px;
  padding: 0 6px;
  border-radius: 9px;
  background: var(--bs-color-fill-hover);
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-xs);
  line-height: 18px;
  text-align: center;
}

.section-empty {
  padding: var(--bs-space-2) 0;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.row-list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.row {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  padding: var(--bs-space-2) var(--bs-space-1);
  border-radius: var(--bs-radius-sm);
  cursor: pointer;
  font-size: var(--bs-typography-font-size-sm);
}

.row:hover {
  background: var(--bs-color-fill-hover);
}

.row-primary {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--bs-color-fg-link);
  font-weight: 500;
}

.row-secondary {
  flex: none;
  max-width: 40%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-xs);
}
</style>
