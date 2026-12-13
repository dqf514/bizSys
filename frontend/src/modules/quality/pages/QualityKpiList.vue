<script setup lang="ts">
/**
 * 质量 KPI（`qms_kpi`）。
 *
 * `(kpi_code, period)` 是复合唯一键（后端校验）；发布（`confirmed`）后锁定，只允许重新打开。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { qualityKpiApi } from '@/api/quality'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'QualityKpiList' })

const NS = 'quality.kpi'

const columns: ListColumn[] = [
  { prop: 'kpiCode', minWidth: 150, showOverflowTooltip: true },
  { prop: 'kpiName', minWidth: 180, showOverflowTooltip: true },
  { prop: 'period', width: 120 },
  { prop: 'target', width: 110, align: 'right' },
  { prop: 'actual', width: 110, align: 'right' },
  { prop: 'unit', width: 90 },
  { prop: 'owner', width: 120, showOverflowTooltip: true },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'kpi_code', labelKey: `${NS}.field.kpi_code`, width: 160 },
  { key: 'period', labelKey: `${NS}.field.period`, width: 140 },
  { key: 'owner', labelKey: `${NS}.field.owner`, width: 150 },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="qualityKpiApi"
    perm-prefix="quality:kpi"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['confirmed']"
    doc-no-prop="kpiCode"
  />
</template>
