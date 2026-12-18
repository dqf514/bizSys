<script setup lang="ts">
/**
 * 废弃物记录（`ehs_waste_record`）。
 *
 * 状态机 `recorded → stored → disposed`：入暂存间必须给暂存位置、处置必须给处置方式与处置日期
 * （缺字段时 `TransitionBar` 会弹补齐表单）。已处置即成证据（锁定）。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { wasteRecordApi } from '@/api/ehs'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'WasteRecordList' })

const NS = 'ehs.waste'
const { opts, fmt } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'wasteNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'wasteType', width: 130, formatter: fmt('wasteType') },
  { prop: 'source', minWidth: 170, showOverflowTooltip: true },
  { prop: 'projectNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'qty', width: 100 },
  { prop: 'unit', width: 90 },
  { prop: 'storageLocation', minWidth: 160, showOverflowTooltip: true },
  { prop: 'disposeMethod', width: 140, formatter: fmt('disposeMethod') },
  { prop: 'disposeDate', width: 120 },
  { prop: 'disposer', minWidth: 120, showOverflowTooltip: true },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  {
    key: 'waste_type',
    labelKey: `${NS}.field.waste_type`,
    type: 'select',
    options: opts('waste_type'),
    width: 150,
  },
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 160 },
  { key: 'storage_location', labelKey: `${NS}.field.storage_location`, width: 170 },
  {
    key: 'dispose_method',
    labelKey: `${NS}.field.dispose_method`,
    type: 'select',
    options: opts('dispose_method'),
    width: 150,
  },
  { key: 'disposer', labelKey: `${NS}.field.disposer`, width: 150 },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="wasteRecordApi"
    perm-prefix="ehs:waste"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['disposed']"
    doc-no-prop="wasteNo"
    :system-fields="['waste_no']"
  />
</template>
