<script setup lang="ts">
/**
 * 成本分桶展示（模型中心 0.39.0）：按成本类型 / 按来源两条横向占比条 + 基线 / 实际 / 合计。
 *
 * 口径只有一份 —— 后端 `project/service.py::cost_summary`（基线 = `source_type='quote'`，
 * 其余来源算实际），本组件**不做任何再归类**；类型 / 来源的中文标签走字典
 * `mc_cost_type` / `mc_cost_source`（含 `labelEn`），不写死。
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { useDictOptions } from '@/composables/useDict'
import type { McCostTotals } from '@/api/types'

const props = withDefaults(
  defineProps<{
    totals: McCostTotals | null
    /** 后端下发的成本类型全集（决定行的展示顺序；不传则按出参键顺序） */
    costTypes?: string[]
    costSources?: string[]
    /** 是否显示底部的基线 / 实际 / 合计 */
    showSummary?: boolean
  }>(),
  {
    costTypes: () => [],
    costSources: () => [],
    showSummary: true,
  },
)

const { t } = useI18n()
const costTypeDict = useDictOptions('mc_cost_type')
const sourceTypeDict = useDictOptions('mc_cost_source')

interface BucketRow {
  code: string
  label: string
  amount: number
  width: string
}

function labelOf(opts: { label: string; value: string }[], code: string): string {
  return opts.find((o) => o.value === code)?.label ?? code
}

function bucketRows(
  bucket: Record<string, number> | undefined,
  order: string[],
  opts: { label: string; value: string }[],
): BucketRow[] {
  const map = bucket ?? {}
  const codes = [...order.filter((c) => c in map), ...Object.keys(map).filter((c) => !order.includes(c))]
  const max = Math.max(0, ...codes.map((c) => Number(map[c]) || 0))
  return codes.map((code) => {
    const amount = Number(map[code]) || 0
    return {
      code,
      label: labelOf(opts, code),
      amount,
      width: max > 0 ? `${Math.min(100, Math.round((amount / max) * 100))}%` : '0%',
    }
  })
}

const typeRows = computed(() => bucketRows(props.totals?.byType, props.costTypes, costTypeDict.opts.value))
const sourceRows = computed(() => bucketRows(props.totals?.bySource, props.costSources, sourceTypeDict.opts.value))

function fmt(value: number | undefined | null): string {
  return (Number(value) || 0).toFixed(2)
}
</script>

<template>
  <div class="cost-breakdown">
    <div v-if="props.showSummary" class="cost-summary">
      <div class="cost-summary-item">
        <span class="cost-summary-label">{{ t('modelcenter.cost.baseline') }}</span>
        <span class="cost-summary-value">{{ fmt(props.totals?.baseline) }}</span>
      </div>
      <div class="cost-summary-item">
        <span class="cost-summary-label">{{ t('modelcenter.cost.actual') }}</span>
        <span class="cost-summary-value">{{ fmt(props.totals?.actual) }}</span>
      </div>
      <div class="cost-summary-item is-total">
        <span class="cost-summary-label">{{ t('modelcenter.cost.total') }}</span>
        <span class="cost-summary-value">{{ fmt(props.totals?.total) }}</span>
      </div>
    </div>

    <div class="cost-buckets">
      <div class="cost-bucket">
        <div class="cost-bucket-title">{{ t('modelcenter.cost.byType') }}</div>
        <div v-if="!typeRows.length" class="cost-empty">{{ t('modelcenter.common.noData') }}</div>
        <div v-for="row in typeRows" :key="`type-${row.code}`" class="cost-row">
          <span class="cost-row-label">{{ row.label }}</span>
          <span class="cost-row-track"><span class="cost-row-fill" :style="{ width: row.width }" /></span>
          <span class="cost-row-amount">{{ fmt(row.amount) }}</span>
        </div>
      </div>

      <div class="cost-bucket">
        <div class="cost-bucket-title">{{ t('modelcenter.cost.bySource') }}</div>
        <div v-if="!sourceRows.length" class="cost-empty">{{ t('modelcenter.common.noData') }}</div>
        <div v-for="row in sourceRows" :key="`source-${row.code}`" class="cost-row">
          <span class="cost-row-label">{{ row.label }}</span>
          <span class="cost-row-track"><span class="cost-row-fill is-source" :style="{ width: row.width }" /></span>
          <span class="cost-row-amount">{{ fmt(row.amount) }}</span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.cost-breakdown {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.cost-summary {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-3);
}

.cost-summary-item {
  display: flex;
  align-items: baseline;
  gap: var(--bs-space-2);
}

.cost-summary-label {
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-xs);
}

.cost-summary-value {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.cost-summary-item.is-total .cost-summary-value {
  color: var(--bs-color-brand-primary);
}

.cost-buckets {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: var(--bs-space-3);
}

.cost-bucket {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}

.cost-bucket-title {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.cost-empty {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
}

.cost-row {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  font-size: var(--bs-typography-font-size-sm);
}

.cost-row-label {
  flex: 0 0 96px;
  color: var(--bs-color-fg-secondary);
}

.cost-row-track {
  flex: 1;
  min-width: 60px;
  height: 8px;
  border-radius: var(--bs-radius-full);
  background: var(--bs-color-fill-lighter);
  overflow: hidden;
}

.cost-row-fill {
  display: block;
  height: 100%;
  border-radius: var(--bs-radius-full);
  background: var(--bs-color-chart-1);
}

.cost-row-fill.is-source {
  background: var(--bs-color-chart-2);
}

.cost-row-amount {
  min-width: 96px;
  text-align: right;
  color: var(--bs-color-fg-default);
}

@media (max-width: 767px) {
  .cost-buckets {
    grid-template-columns: 1fr;
  }

  .cost-row-label {
    flex-basis: 72px;
  }
}
</style>
