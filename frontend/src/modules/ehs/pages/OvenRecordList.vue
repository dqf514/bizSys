<script setup lang="ts">
/**
 * 烘箱记录（`ehs_oven_record`）。
 *
 * 设备 / 项目 / 零件都是**硬引用**（必须真实存在）；单号一律按编号规则自动发放（`OV`，
 * 0.60.0 起不接受手填）。确认后即成证据（锁定）。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { ovenRecordApi } from '@/api/ehs'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'OvenRecordList' })

const NS = 'ehs.oven'
const { opts, fmt } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'ovenRecordNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'ovenNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'projectNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'partNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'bakeDate', width: 120 },
  { prop: 'temperature', width: 120 },
  { prop: 'durationHours', width: 120 },
  { prop: 'operator', minWidth: 120, showOverflowTooltip: true },
  { prop: 'result', width: 110, formatter: fmt('result') },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'oven_no', labelKey: `${NS}.field.oven_no`, width: 160 },
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 160 },
  { key: 'part_no', labelKey: `${NS}.field.part_no`, width: 160 },
  { key: 'result', labelKey: `${NS}.field.result`, type: 'select', options: opts('result'), width: 130 },
  { key: 'operator', labelKey: `${NS}.field.operator`, width: 150 },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="ovenRecordApi"
    perm-prefix="ehs:oven"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['confirmed']"
    doc-no-prop="ovenRecordNo"
    :system-fields="['oven_record_no']"
  />
</template>
