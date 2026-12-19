<script setup lang="ts">
/**
 * 检验单（`qms_inspection`，含来料 IQC）。
 *
 * **判定即联动**：判定为不合格且处置是「退货 / 让步接收 / 报废」时，后端自动生成 NCR
 * （事件订阅 `mc.qms_inspection_judged`）。判定结论与处置在弹窗里录，表格只做展示。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import DispositionTag from '@/modules/quality/components/DispositionTag.vue'
import { inspectionApi } from '@/api/quality'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'InspectionList' })

const NS = 'quality.inspection'
const { opts, fmt } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'inspectionNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'inspectionType', width: 110, formatter: fmt('inspectionType') },
  { prop: 'projectNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'partNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'sourceNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'qty', width: 100, align: 'right' },
  { prop: 'result', width: 110, formatter: fmt('result') },
  { prop: 'ncHandling', slot: 'disposition', width: 120 },
  {
    prop: 'inspector',
    width: 110,
    showOverflowTooltip: true,
    // FB202612170001 §四.8：优先展示姓名（后端 enrich 批量解析），解析不到回落账号
    formatter: (row) => String(row.inspectorName || row.inspector || '-'),
  },
  { prop: 'inspectDate', width: 120 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 180 },
  {
    key: 'inspection_type',
    labelKey: `${NS}.field.inspection_type`,
    type: 'select',
    options: opts('inspection_type'),
    width: 150,
  },
  {
    key: 'source_type',
    labelKey: `${NS}.field.source_type`,
    type: 'select',
    options: opts('source_type'),
    width: 150,
  },
  { key: 'result', labelKey: `${NS}.field.result`, type: 'select', options: opts('result'), width: 140 },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="inspectionApi"
    perm-prefix="quality:inspection"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['judged']"
    doc-no-prop="inspectionNo"
    related-kind="qms_inspection"
    :system-fields="['inspection_no']"
  >
    <template #disposition="{ row }">
      <DispositionTag :value="String(row.ncHandling || '')" :ns="NS" />
    </template>
  </LedgerPage>
</template>
