<script setup lang="ts">
/**
 * 加工工单（`mes_work_order`）。
 *
 * **首件未判定时禁止完工**（后端守卫）：`first_piece_result` 必须先判「合格 / 不合格」。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { workOrderApi } from '@/api/mes'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'WorkOrderList' })

const NS = 'mes.workOrder'
const { opts } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'workOrderNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'projectNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'partNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'processStepNo', width: 120 },
  { prop: 'machineId', width: 120, showOverflowTooltip: true },
  { prop: 'operatorId', width: 110, showOverflowTooltip: true },
  { prop: 'quantityGood', width: 110, align: 'right' },
  { prop: 'quantityScrap', width: 110, align: 'right' },
  { prop: 'firstPieceResult', width: 120 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 180 },
  {
    key: 'first_piece_result',
    labelKey: `${NS}.field.first_piece_result`,
    type: 'select',
    options: opts('first_piece_result'),
    width: 160,
  },
  {
    key: 'anomaly_flag',
    labelKey: `${NS}.field.anomaly_flag`,
    type: 'select',
    options: opts('anomaly_flag'),
    width: 140,
  },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="workOrderApi"
    perm-prefix="mes:workOrder"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['done', 'frozen']"
    doc-no-prop="workOrderNo"
    related-kind="mes_work_order"
    :system-fields="['work_order_no']"
  />
</template>
