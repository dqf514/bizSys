<script setup lang="ts">
/** 外协（`mes_outsourcing`）：下单 → 加工 → 回厂 → 验收（验收后由联动做成本归集）。 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { outsourcingApi } from '@/api/mes'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'OutsourcingList' })

const NS = 'mes.outsourcing'
const { opts } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'orderNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'projectNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'supplier', minWidth: 160, showOverflowTooltip: true },
  { prop: 'partNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'qty', width: 100, align: 'right' },
  { prop: 'price', width: 110, align: 'right' },
  { prop: 'promisedDate', width: 120 },
  { prop: 'iqcResult', width: 110 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 180 },
  { key: 'supplier', labelKey: `${NS}.field.supplier`, width: 180 },
  {
    key: 'iqc_result',
    labelKey: `${NS}.field.iqc_result`,
    type: 'select',
    options: opts('iqc_result'),
    width: 150,
  },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="outsourcingApi"
    perm-prefix="mes:outsourcing"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['accepted']"
    doc-no-prop="orderNo"
    :system-fields="['order_no']"
  />
</template>
