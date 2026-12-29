<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import WidgetShell from './WidgetShell.vue'
import { getOpsMetrics, type OpsMetrics } from '@/api/workbench'
import { useDictOptions } from '@/composables/useDict'

defineOptions({ name: 'CenterOpsCard' })

const { t } = useI18n()
const router = useRouter()
const { opts: centerOptions } = useDictOptions('biz_center')

const selected = ref('wt')
const loading = ref(false)
const data = ref<OpsMetrics | null>(null)

const items = computed(() => {
  const val = (k: keyof OpsMetrics) => Number(data.value?.[k] ?? 0)
  return [
    { key: 'taskInProgress', label: t('workbench.opsCenter.taskInProgress'), value: val('taskInProgress'), tone: '' },
    { key: 'taskOverdue', label: t('workbench.opsCenter.taskOverdue'), value: val('taskOverdue'), tone: val('taskOverdue') ? 'danger' : '' },
    { key: 'materialShortageItems', label: t('workbench.opsCenter.materialShortageItems'), value: val('materialShortageItems'), tone: val('materialShortageItems') ? 'warning' : '' },
    { key: 'openOpsItems', label: t('workbench.opsCenter.openOpsItems'), value: val('openOpsItems'), tone: '' },
  ]
})

async function load() {
  if (!selected.value) return
  loading.value = true
  try {
    data.value = await getOpsMetrics(selected.value)
  } catch {
    data.value = null
  } finally {
    loading.value = false
  }
}

watch(selected, () => void load())
watch(centerOptions, (list) => {
  if (list.length && !list.some((o) => o.value === selected.value)) {
    selected.value = list[0]?.value ?? selected.value
  }
})

onMounted(() => {
  if (centerOptions.value.length && !centerOptions.value.some((o) => o.value === selected.value)) {
    selected.value = centerOptions.value[0]?.value ?? 'wt'
  }
  void load()
})
</script>

<template>
  <WidgetShell :title="t('workbench.opsCenter.centerCardTitle')" :loading="loading">
    <template #actions>
      <el-button
        link
        type="primary"
        size="small"
        @click="router.push({ path: '/center-ops', query: { center: selected } })"
      >
        {{ t('workbench.opsCenter.enterBoard') }}
      </el-button>
    </template>
    <el-radio-group v-model="selected" size="small" class="center-switch">
      <el-radio-button v-for="o in centerOptions" :key="o.value" :value="o.value">
        {{ o.label }}
      </el-radio-button>
    </el-radio-group>
    <div class="ops-kpi-grid">
      <div v-for="it in items" :key="it.key" class="ops-kpi-item">
        <div class="ops-kpi-value" :class="it.tone ? `is-${it.tone}` : ''">{{ it.value }}</div>
        <div class="ops-kpi-label">{{ it.label }}</div>
      </div>
    </div>
  </WidgetShell>
</template>

<style scoped>
.center-switch {
  margin-bottom: var(--bs-space-3);
}

.ops-kpi-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--bs-space-2);
}

.ops-kpi-item {
  padding: var(--bs-space-2) var(--bs-space-3);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-app);
}

.ops-kpi-value {
  font-size: var(--bs-typography-font-size-lg);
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
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}
</style>
