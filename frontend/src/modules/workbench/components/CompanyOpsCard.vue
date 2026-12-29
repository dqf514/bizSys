<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import WidgetShell from './WidgetShell.vue'
import { getOpsMetrics, type OpsMetrics } from '@/api/workbench'

defineOptions({ name: 'CompanyOpsCard' })

const { t } = useI18n()
const router = useRouter()

const loading = ref(false)
const data = ref<OpsMetrics | null>(null)

const items = computed(() => {
  const d = data.value
  const val = (k: keyof OpsMetrics) => Number(d?.[k] ?? 0)
  return [
    { key: 'taskInProgress', label: t('workbench.opsCenter.taskInProgress'), value: val('taskInProgress'), tone: '' },
    { key: 'taskOverdue', label: t('workbench.opsCenter.taskOverdue'), value: val('taskOverdue'), tone: val('taskOverdue') ? 'danger' : '' },
    { key: 'contractApproving', label: t('workbench.opsCenter.contractApproving'), value: val('contractApproving'), tone: '' },
    { key: 'runningApprovals', label: t('workbench.opsCenter.runningApprovals'), value: val('runningApprovals'), tone: '' },
    { key: 'materialShortageItems', label: t('workbench.opsCenter.materialShortageItems'), value: val('materialShortageItems'), tone: val('materialShortageItems') ? 'warning' : '' },
    { key: 'kittingShortage', label: t('workbench.opsCenter.kittingShortage'), value: val('kittingShortage'), tone: val('kittingShortage') ? 'warning' : '' },
    { key: 'toolLoanOverdue', label: t('workbench.opsCenter.toolLoanOverdue'), value: val('toolLoanOverdue'), tone: val('toolLoanOverdue') ? 'danger' : '' },
    { key: 'openOpsItems', label: t('workbench.opsCenter.openOpsItems'), value: val('openOpsItems'), tone: '' },
  ]
})

async function load() {
  loading.value = true
  try {
    data.value = await getOpsMetrics('')
  } catch {
    data.value = null
  } finally {
    loading.value = false
  }
}

onMounted(() => void load())
</script>

<template>
  <WidgetShell :title="t('workbench.opsCenter.companyTitle')" :loading="loading">
    <template #actions>
      <el-button link type="primary" size="small" @click="router.push('/center-ops')">
        {{ t('workbench.opsCenter.viewBoard') }}
      </el-button>
    </template>
    <div class="ops-kpi-grid">
      <div v-for="it in items" :key="it.key" class="ops-kpi-item">
        <div class="ops-kpi-value" :class="it.tone ? `is-${it.tone}` : ''">{{ it.value }}</div>
        <div class="ops-kpi-label">{{ it.label }}</div>
      </div>
    </div>
  </WidgetShell>
</template>

<style scoped>
.ops-kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--bs-space-3);
}

.ops-kpi-item {
  padding: var(--bs-space-2) var(--bs-space-3);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-app);
}

.ops-kpi-value {
  font-size: var(--bs-typography-font-size-xl, 22px);
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.ops-kpi-value.is-danger {
  color: var(--bs-color-semantic-danger);
}

.ops-kpi-value.is-warning {
  color: var(--bs-color-semantic-warning);
}

.ops-kpi-label {
  margin-top: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}
</style>
