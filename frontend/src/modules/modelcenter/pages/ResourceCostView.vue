<script setup lang="ts">
/**
 * 资源与成本（模型中心 0.39.0，`GET /modelcenter/views/resource-cost`）。
 *
 * 成本口径说明（`caliber` / `caliberEn`）**由服务端下发**，前端按 locale 选一条显示，
 * 不写死口径文案 —— 成本永不与 `fin_settlement` 合并，这条口径只在一处维护。
 * 能耗分项标签走字典 `mc_energy_scope`（含 `labelEn`）。
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import PageHeader from '@/components/common/PageHeader.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import KpiTile from '@/modules/modelcenter/components/KpiTile.vue'
import CostBreakdown from '@/modules/modelcenter/components/CostBreakdown.vue'
import SectionCard from '@/modules/modelcenter/components/SectionCard.vue'
import { useDictOptions } from '@/composables/useDict'
import { getResourceCostView } from '@/api/modelcenter'
import type { McResourceCostView } from '@/api/types'

defineOptions({ name: 'ResourceCostView' })

const { t, locale } = useI18n()
const energyDict = useDictOptions('mc_energy_scope')

const loading = ref(false)
const failed = ref(false)
const data = ref<McResourceCostView | null>(null)

const unitCount = computed(() => t('modelcenter.common.unitCount'))
const unitYuan = computed(() => t('modelcenter.common.unitYuan'))
const unitHour = computed(() => t('modelcenter.common.unitHour'))

const caliberText = computed(() => {
  const row = data.value
  if (!row) return ''
  return locale.value.startsWith('zh') ? row.caliber || row.caliberEn : row.caliberEn || row.caliber
})

// 基线（预算）与实际成本**分列展示、绝不相加**（FB202612150009）——服务端已分列，前端照分列渲染
const periodColumns: ListColumn[] = [
  { prop: 'period', labelKey: 'modelcenter.resource.period', minWidth: 120 },
  { prop: 'baseline', labelKey: 'modelcenter.cost.baseline', width: 150, align: 'right', slot: 'baseline' },
  { prop: 'actual', labelKey: 'modelcenter.cost.actual', width: 150, align: 'right', slot: 'actual' },
]

const topColumns: ListColumn[] = [
  { prop: 'projectNo', labelKey: 'modelcenter.resource.projectNo', width: 150, showOverflowTooltip: true },
  { prop: 'projectName', labelKey: 'modelcenter.resource.projectName', minWidth: 160, showOverflowTooltip: true },
  { prop: 'baseline', labelKey: 'modelcenter.cost.baseline', width: 140, align: 'right', slot: 'baseline' },
  { prop: 'actual', labelKey: 'modelcenter.cost.actual', width: 140, align: 'right', slot: 'actual' },
  // 偏差标签走 cost 命名空间（与 BiSummary / 成本归集页共用同一口径文案）
  { prop: 'variance', labelKey: 'modelcenter.cost.varianceLabel', width: 140, align: 'right', slot: 'variance' },
]

const energyColumns: ListColumn[] = [
  { prop: 'scope', labelKey: 'modelcenter.resource.energy.scope', minWidth: 160, slot: 'scope' },
  { prop: 'unit', labelKey: 'modelcenter.resource.energy.unit', width: 120 },
  { prop: 'records', labelKey: 'modelcenter.resource.energy.records', width: 120, align: 'right' },
  { prop: 'amount', labelKey: 'modelcenter.resource.energy.amount', width: 150, align: 'right', slot: 'amount' },
]

function scopeLabel(scope: string): string {
  return energyDict.opts.value.find((o) => o.value === scope)?.label ?? scope
}

function fmt(value: number | undefined | null): string {
  return (Number(value) || 0).toFixed(2)
}

async function load() {
  loading.value = true
  failed.value = false
  try {
    data.value = await getResourceCostView()
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="bs-page bs-page--scroll">
    <PageHeader :title="t('modelcenter.resource.title')">
      <template #actions>
        <el-button :loading="loading" @click="load">{{ t('modelcenter.common.refresh') }}</el-button>
      </template>
    </PageHeader>

    <el-alert v-if="failed" type="error" :closable="false" :title="t('modelcenter.common.loadFailed')" />
    <el-alert v-if="caliberText" type="info" :closable="false" :title="caliberText" />

    <div v-if="data" class="rc-meta">{{ t('modelcenter.common.asOf') }}: {{ data.asOf || '-' }}</div>

    <SectionCard :title="t('modelcenter.resource.cost')">
      <CostBreakdown :totals="data?.cost ?? null" />
      <div class="rc-sub-title">{{ t('modelcenter.resource.byPeriod') }}</div>
      <ListTable
        :columns="periodColumns"
        :data="data?.byPeriod ?? []"
        :loading="loading"
        :show-pagination="false"
        height="300"
      >
        <template #baseline="{ row }">{{ fmt(row.baseline) }}</template>
        <template #actual="{ row }">{{ fmt(row.actual) }}</template>
      </ListTable>
    </SectionCard>

    <SectionCard :title="t('modelcenter.resource.topProjects')">
      <ListTable
        :columns="topColumns"
        :data="data?.topProjects ?? []"
        :loading="loading"
        :show-pagination="false"
        height="320"
      >
        <template #baseline="{ row }">{{ fmt(row.baseline) }}</template>
        <template #actual="{ row }">{{ fmt(row.actual) }}</template>
        <template #variance="{ row }">
          <span :class="{ 'rc-over': Number(row.variance) > 0 }">{{ fmt(row.variance) }}</span>
        </template>
      </ListTable>
    </SectionCard>

    <SectionCard :title="t('modelcenter.resource.maint.title')">
      <div class="rc-kpi-grid">
        <KpiTile :label="t('modelcenter.resource.maint.orders')" :value="data?.maint.orders ?? 0" :unit="unitCount" />
        <KpiTile :label="t('modelcenter.resource.maint.cost')" :value="fmt(data?.maint.cost)" :unit="unitYuan" />
        <KpiTile
          :label="t('modelcenter.resource.maint.overdue')"
          :value="data?.maint.overdue ?? 0"
          :unit="unitCount"
          :tone="(data?.maint.overdue ?? 0) > 0 ? 'warning' : 'success'"
        />
      </div>
    </SectionCard>

    <SectionCard :title="t('modelcenter.resource.turntable.title')">
      <div class="rc-kpi-grid">
        <KpiTile :label="t('modelcenter.resource.turntable.jobs')" :value="data?.turntable.jobs ?? 0" :unit="unitCount" />
        <KpiTile :label="t('modelcenter.resource.turntable.hours')" :value="fmt(data?.turntable.hours)" :unit="unitHour" />
      </div>
    </SectionCard>

    <SectionCard :title="t('modelcenter.resource.energy.title')">
      <ListTable
        :columns="energyColumns"
        :data="data?.energy ?? []"
        :loading="loading"
        :show-pagination="false"
        height="300"
      >
        <template #scope="{ row }">{{ scopeLabel(row.scope) }}</template>
        <template #amount="{ row }">{{ fmt(row.amount) }}</template>
      </ListTable>
    </SectionCard>
  </div>
</template>

<style scoped>
.rc-meta {
  flex-shrink: 0;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.rc-kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
  gap: var(--bs-space-3);
}

.rc-sub-title {
  font-weight: 600;
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-sm);
}

/* 偏差超支标红（实际 > 基线） */
.rc-over {
  color: var(--bs-color-semantic-danger);
  font-weight: 600;
}
</style>
