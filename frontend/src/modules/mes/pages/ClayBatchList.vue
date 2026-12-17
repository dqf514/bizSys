<script setup lang="ts">
/** 油泥批次（`mes_clay_batch`）：油泥敷涂 / CNC 粗加工 / 刮刀 / 喷漆工序的过程记录。 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { clayBatchApi } from '@/api/mes'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'ClayBatchList' })

const NS = 'mes.clayBatch'
const { opts, fmt } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'clayBatchNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'projectNo', minWidth: 140, showOverflowTooltip: true },
  // FB202612170001 §四.7：枚举列必须渲染译文（键已存在，此前漏挂 formatter）
  { prop: 'coreMaterial', width: 110, formatter: fmt('coreMaterial') },
  { prop: 'processStep', width: 130, formatter: fmt('processStep') },
  { prop: 'laborHour', width: 110, align: 'right' },
  { prop: 'cncHour', width: 110, align: 'right' },
  { prop: 'revisionSnapshot', minWidth: 140, showOverflowTooltip: true },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 180 },
  {
    key: 'core_material',
    labelKey: `${NS}.field.core_material`,
    type: 'select',
    options: opts('core_material'),
    width: 150,
  },
  {
    key: 'process_step',
    labelKey: `${NS}.field.process_step`,
    type: 'select',
    options: opts('process_step'),
    width: 170,
  },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="clayBatchApi"
    perm-prefix="mes:clayBatch"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['done', 'frozen']"
    doc-no-prop="clayBatchNo"
    :system-fields="['clay_batch_no']"
  />
</template>
