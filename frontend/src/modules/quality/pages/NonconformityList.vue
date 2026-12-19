<script setup lang="ts">
/**
 * 不合格品 NCR（`qms_nonconformity`）。
 *
 * 处置方式在「整改」边上必填（`need`），验证结论在「验证」边上必填；
 * 验证不通过会退回「分析中」。被 CAPA 引用的 NCR 不允许删除（后端 `guard_delete`）。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import DispositionTag from '@/modules/quality/components/DispositionTag.vue'
import { nonconformityApi } from '@/api/quality'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'NonconformityList' })

const NS = 'quality.ncr'
const { opts, fmt } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'ncrNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'projectNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'partNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'severity', width: 100, formatter: fmt('severity') },
  { prop: 'disposition', slot: 'disposition', width: 120 },
  { prop: 'responsible', width: 120, showOverflowTooltip: true },
  { prop: 'dueDate', width: 120 },
  { prop: 'sourceNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 180 },
  { key: 'severity', labelKey: `${NS}.field.severity`, type: 'select', options: opts('severity'), width: 140 },
  {
    key: 'disposition',
    labelKey: `${NS}.field.disposition`,
    type: 'select',
    options: opts('disposition'),
    width: 150,
  },
  {
    key: 'source_type',
    labelKey: `${NS}.field.source_type`,
    type: 'select',
    options: opts('source_type'),
    width: 150,
  },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="nonconformityApi"
    perm-prefix="quality:ncr"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['closed']"
    doc-no-prop="ncrNo"
    related-kind="qms_nonconformity"
    :system-fields="['ncr_no']"
  >
    <template #disposition="{ row }">
      <DispositionTag :value="String(row.disposition || '')" :ns="NS" />
    </template>
  </LedgerPage>
</template>
