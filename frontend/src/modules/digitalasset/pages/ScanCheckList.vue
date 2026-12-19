<script setup lang="ts">
/** 扫描比对（`das_scan_check`）：数模与实物的偏差比对，判定完成后锁定。 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { scanCheckApi } from '@/api/digitalasset'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'ScanCheckList' })

const NS = 'digitalasset.scan'
const { opts, fmt } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'scanNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'projectNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'assetId', minWidth: 140, showOverflowTooltip: true },
  // FB202612150010 #10③：枚举列渲染译文（option 键两侧早已就位，列上漏挂 formatter）
  { prop: 'scanDevice', width: 130, formatter: fmt('scanDevice') },
  { prop: 'deviationMax', width: 120, align: 'right' },
  { prop: 'result', width: 100, formatter: fmt('result') },
  { prop: 'inspector', width: 110, showOverflowTooltip: true },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 180 },
  {
    key: 'scan_device',
    labelKey: `${NS}.field.scan_device`,
    type: 'select',
    options: opts('scan_device'),
    width: 170,
  },
  { key: 'result', labelKey: `${NS}.field.result`, type: 'select', options: opts('result'), width: 140 },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="scanCheckApi"
    perm-prefix="digitalasset:scan"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['done']"
    doc-no-prop="scanNo"
    related-kind="das_scan_check"
    :system-fields="['scan_no']"
  />
</template>
