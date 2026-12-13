<script setup lang="ts">
/** 涂装（`mes_coat_job`）：喷涂许可 → 喷涂 → 烘烤 → 完工。 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { coatJobApi } from '@/api/mes'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'CoatJobList' })

const NS = 'mes.coatJob'
const { opts } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'coatJobNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'projectNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'paintColorNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'filmThickness', width: 120, align: 'right' },
  { prop: 'bakeCurveId', width: 130, showOverflowTooltip: true },
  { prop: 'sprayPermit', width: 110 },
  { prop: 'operator', width: 110, showOverflowTooltip: true },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 180 },
  {
    key: 'spray_permit',
    labelKey: `${NS}.field.spray_permit`,
    type: 'select',
    options: opts('spray_permit'),
    width: 150,
  },
  { key: 'operator', labelKey: `${NS}.field.operator`, width: 150 },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="coatJobApi"
    perm-prefix="mes:coatJob"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['done']"
    doc-no-prop="coatJobNo"
    :system-fields="['coat_job_no']"
  />
</template>
