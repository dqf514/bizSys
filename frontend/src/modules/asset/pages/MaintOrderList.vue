<script setup lang="ts">
/**
 * 保养 / 维修工单（`ast_maint_order`）。
 *
 * 完工时完成日期不得早于开始日期（后端守卫）；延迟要填延迟原因，可从延迟态恢复。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { maintOrderApi } from '@/api/asset'
import MaintSparePanel from '../components/MaintSparePanel.vue'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'MaintOrderList' })

const NS = 'asset.maintOrder'
const { opts, fmt } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'orderNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'equipmentNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'orderType', width: 110, formatter: fmt('orderType') },
  { prop: 'planDate', width: 120 },
  { prop: 'startDate', width: 120 },
  { prop: 'endDate', width: 120 },
  { prop: 'maintainer', width: 120, showOverflowTooltip: true },
  { prop: 'cost', width: 110, align: 'right' },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'equipment_no', labelKey: `${NS}.field.equipment_no`, width: 170 },
  { key: 'maintainer', labelKey: `${NS}.field.maintainer`, width: 150 },
  {
    key: 'order_type',
    labelKey: `${NS}.field.order_type`,
    type: 'select',
    options: opts('order_type'),
    width: 140,
  },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="maintOrderApi"
    perm-prefix="asset:maintOrder"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['done']"
    doc-no-prop="orderNo"
    related-kind="ast_maint_order"
    :system-fields="['order_no']"
  >
    <template #formExtra="{ row, mode, reload }">
      <MaintSparePanel
        v-if="row && mode === 'view' && row.id"
        :key="String(row.id)"
        :row="row"
        :reload="reload"
      />
    </template>
  </LedgerPage>

</template>
