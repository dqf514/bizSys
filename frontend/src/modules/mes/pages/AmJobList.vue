<script setup lang="ts">
/** 增材制造（`mes_am_job`）：切片 → 打印 → 后处理 → 完工。 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { amJobApi } from '@/api/mes'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'AmJobList' })

const NS = 'mes.amJob'
const { opts } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'amJobNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'projectNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'amProcessType', width: 120 },
  { prop: 'sliceFileNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'materialGrade', width: 130, showOverflowTooltip: true },
  { prop: 'amResult', width: 130 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 180 },
  {
    key: 'am_process_type',
    labelKey: `${NS}.field.am_process_type`,
    type: 'select',
    options: opts('am_process_type'),
    width: 150,
  },
  { key: 'am_result', labelKey: `${NS}.field.am_result`, type: 'select', options: opts('am_result'), width: 160 },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="amJobApi"
    perm-prefix="mes:amJob"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['done', 'frozen']"
    doc-no-prop="amJobNo"
    :system-fields="['am_job_no']"
  />
</template>
