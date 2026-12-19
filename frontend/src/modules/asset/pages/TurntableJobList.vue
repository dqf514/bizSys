<script setup lang="ts">
/**
 * 转台作业（`ast_turntable_job`）。
 *
 * 开工时所用平台不得处于停用状态（后端守卫）。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { turntableJobApi } from '@/api/asset'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'TurntableJobList' })

const NS = 'asset.turntableJob'

const columns: ListColumn[] = [
  { prop: 'jobNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'projectNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'partNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'workOrderNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'plateNo', width: 130, showOverflowTooltip: true },
  { prop: 'jobDate', width: 120 },
  { prop: 'angle', width: 110, align: 'right' },
  { prop: 'operator', width: 120, showOverflowTooltip: true },
  { prop: 'durationHours', width: 120, align: 'right' },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 180 },
  { key: 'plate_no', labelKey: `${NS}.field.plate_no`, width: 150 },
  { key: 'operator', labelKey: `${NS}.field.operator`, width: 150 },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="turntableJobApi"
    perm-prefix="asset:turntableJob"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['done']"
    doc-no-prop="jobNo"
    related-kind="ast_turntable_job"
    :system-fields="['job_no']"
  />
</template>
