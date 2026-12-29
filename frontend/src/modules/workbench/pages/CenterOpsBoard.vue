<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import PageHeader from '@/components/common/PageHeader.vue'
import BackButton from '@/components/common/BackButton.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { getOpsMetrics, type OpsMetrics } from '@/api/workbench'
import { listTasks } from '@/api/task'
import { listOpsItems } from '@/api/opsItem'
import { useDictOptions } from '@/composables/useDict'
import { useAuthStore } from '@/stores/auth'

defineOptions({ name: 'CenterOpsBoard' })

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const { opts: centerOptions, items: centerRaw } = useDictOptions('biz_center')

const selected = ref(typeof route.query.center === 'string' ? route.query.center : 'wt')
const loading = ref(false)
const metrics = ref<OpsMetrics | null>(null)
const tasks = ref<Record<string, unknown>[]>([])
const items = ref<Record<string, unknown>[]>([])

const bizBlock = computed(() => {
  const raw = centerRaw.value.find((o) => o.value === selected.value)
  if (!raw) return selected.value === 'wt' ? 'windtunnel_dept' : selected.value === 'mc' ? 'model_center' : ''
  try {
    const ex = JSON.parse(raw.extra || '{}') as { bizBlock?: string }
    return ex.bizBlock || ''
  } catch {
    return ''
  }
})

const kpiList = computed(() => {
  const d = metrics.value
  const val = (k: keyof OpsMetrics) => Number(d?.[k] ?? 0)
  return [
    { key: 'taskInProgress', label: t('workbench.opsCenter.taskInProgress'), value: val('taskInProgress'), tone: '' },
    { key: 'taskOverdue', label: t('workbench.opsCenter.taskOverdue'), value: val('taskOverdue'), tone: val('taskOverdue') ? 'danger' : '' },
    { key: 'taskDraft', label: t('workbench.opsCenter.taskDraft'), value: val('taskDraft'), tone: '' },
    { key: 'contractApproving', label: t('workbench.opsCenter.contractApproving'), value: val('contractApproving'), tone: '' },
    { key: 'runningApprovals', label: t('workbench.opsCenter.runningApprovals'), value: val('runningApprovals'), tone: '' },
    { key: 'materialShortageItems', label: t('workbench.opsCenter.materialShortageItems'), value: val('materialShortageItems'), tone: val('materialShortageItems') ? 'warning' : '' },
    { key: 'openOpsItems', label: t('workbench.opsCenter.openOpsItems'), value: val('openOpsItems'), tone: '' },
  ]
})

const taskColumns: ListColumn[] = [
  { prop: 'taskNo', labelKey: 'workbench.opsCenter.taskNo', width: 150 },
  { prop: 'taskName', labelKey: 'workbench.opsCenter.taskName', minWidth: 200, showOverflowTooltip: true },
  { prop: 'ownerName', labelKey: 'workbench.opsCenter.ownerName', width: 110 },
  { prop: 'status', labelKey: 'common.form.status', width: 110 },
  { prop: 'planFinishDate', labelKey: 'workbench.opsCenter.planFinishDate', width: 130 },
]

const itemColumns: ListColumn[] = [
  { prop: 'title', labelKey: 'workbench.opsCenter.itemTitle', minWidth: 220, showOverflowTooltip: true },
  { prop: 'itemType', labelKey: 'workbench.opsCenter.itemType', width: 150 },
  { prop: 'priority', labelKey: 'workbench.opsCenter.priority', width: 100 },
  { prop: 'createTime', labelKey: 'common.form.createTime', width: 170 },
]

const quickLinks = computed(() => {
  const all: { path: string; labelKey: string }[] = [
    { path: '/task/tasks', labelKey: 'workbench.opsCenter.linkTasks' },
    { path: '/production/schedule', labelKey: 'workbench.opsCenter.linkSchedule' },
    { path: '/asset/material-reqs', labelKey: 'workbench.opsCenter.linkMaterialReq' },
    { path: '/modelcenter/kittings', labelKey: 'workbench.opsCenter.linkKitting' },
    { path: '/asset/tools', labelKey: 'workbench.opsCenter.linkTools' },
    { path: '/modelcenter/projects', labelKey: 'workbench.opsCenter.linkProjects' },
  ]
  return all.filter((l) => auth.allMenuPaths.includes(l.path))
})

async function load() {
  loading.value = true
  try {
    const bb = bizBlock.value
    const [m, taskRes, itemRes] = await Promise.all([
      getOpsMetrics(selected.value),
      listTasks({ page: 1, size: 10, sort: 'update_time:desc', filters: bb ? { biz_block: bb } : {} }),
      listOpsItems({ page: 1, size: 10, filters: { center: selected.value } }),
    ])
    metrics.value = m
    tasks.value = (taskRes.items ?? []) as unknown as Record<string, unknown>[]
    items.value = (itemRes.items ?? []) as unknown as Record<string, unknown>[]
  } catch {
    metrics.value = null
    tasks.value = []
    items.value = []
  } finally {
    loading.value = false
  }
}

watch(selected, (v) => {
  router.replace({ query: { ...route.query, center: v } })
  void load()
})

onMounted(() => void load())
</script>

<template>
  <div class="bs-page bs-page--scroll center-ops-page">
    <PageHeader :title="t('workbench.opsCenter.pageTitle')">
      <template #actions>
        <el-radio-group v-model="selected">
          <el-radio-button v-for="o in centerOptions" :key="o.value" :value="o.value">
            {{ o.label }}
          </el-radio-button>
        </el-radio-group>
        <BackButton />
      </template>
    </PageHeader>

    <div class="bs-page-card kpi-card" v-loading="loading">
      <div class="kpi-grid">
        <div v-for="k in kpiList" :key="k.key" class="kpi-box">
          <div class="kpi-value" :class="k.tone ? `is-${k.tone}` : ''">{{ k.value }}</div>
          <div class="kpi-label">{{ k.label }}</div>
        </div>
      </div>
      <div v-if="quickLinks.length" class="quick-links">
        <el-button
          v-for="q in quickLinks"
          :key="q.path"
          size="small"
          plain
          @click="router.push(q.path)"
        >
          {{ t(q.labelKey) }}
        </el-button>
      </div>
    </div>

    <div class="bs-page-card table-card">
      <div class="card-title">{{ t('workbench.opsCenter.recentTasks') }}</div>
      <ListTable
        :columns="taskColumns"
        :data="tasks"
        :show-pagination="false"
        row-key="id"
      >
        <template #taskNo="{ row }">
          <el-button link type="primary" @click="router.push(`/task/tasks/${row.id}`)">
            {{ row.taskNo }}
          </el-button>
        </template>
        <template #status="{ row }">
          <StatusTag :status="String(row.status)" i18n-prefix="task.task.status" />
        </template>
      </ListTable>
    </div>

    <div class="bs-page-card table-card">
      <div class="card-title">{{ t('workbench.opsCenter.centerItems') }}</div>
      <ListTable
        :columns="itemColumns"
        :data="items"
        :show-pagination="false"
        row-key="id"
      >
        <template #title="{ row }">
          <el-button link type="primary" @click="router.push('/ops-items')">{{ row.title }}</el-button>
        </template>
      </ListTable>
    </div>
  </div>
</template>

<style scoped>
.kpi-card,
.table-card {
  margin-bottom: var(--bs-layout-section-gap);
}

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: var(--bs-space-3);
}

@media (max-width: 1100px) {
  .kpi-grid {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }
}

@media (max-width: 767px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.kpi-box {
  padding: var(--bs-space-3);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-app);
}

.kpi-value {
  font-size: var(--bs-typography-font-size-xl);
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.kpi-value.is-danger {
  color: var(--bs-color-semantic-danger);
}

.kpi-value.is-warning {
  color: var(--bs-color-semantic-warning);
}

.kpi-label {
  margin-top: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.quick-links {
  margin-top: var(--bs-space-3);
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
}

.card-title {
  margin-bottom: var(--bs-space-3);
  font-weight: 600;
  color: var(--bs-color-fg-default);
}
</style>
