<script setup lang="ts">
/**
 * 能耗记录（`ehs_energy_record`）。
 *
 * 归期 `period` 缺省由记录日期派生；确认后即成证据（锁定）。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { energyRecordApi } from '@/api/ehs'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'EnergyRecordList' })

const NS = 'ehs.energy'
const { opts, fmt } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'energyNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'energyScope', width: 130, formatter: fmt('energyScope') },
  { prop: 'projectNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'equipmentNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'period', width: 110 },
  { prop: 'recordDate', width: 120 },
  { prop: 'amount', width: 110 },
  { prop: 'unit', width: 90 },
  { prop: 'meterNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'recorder', minWidth: 120, showOverflowTooltip: true },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  {
    key: 'energy_scope',
    labelKey: `${NS}.field.energy_scope`,
    type: 'select',
    options: opts('energy_scope'),
    width: 150,
  },
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 160 },
  { key: 'equipment_no', labelKey: `${NS}.field.equipment_no`, width: 160 },
  { key: 'period', labelKey: `${NS}.field.period`, width: 130 },
  { key: 'recorder', labelKey: `${NS}.field.recorder`, width: 150 },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="energyRecordApi"
    perm-prefix="ehs:energy"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['confirmed']"
    doc-no-prop="energyNo"
    related-kind="ehs_energy_record"
    :system-fields="['energy_no']"
  />
</template>
