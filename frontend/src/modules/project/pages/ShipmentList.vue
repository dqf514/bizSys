<script setup lang="ts">
/**
 * 项目发运（`prj_shipment`）。
 *
 * **不接审批引擎**：发运 → 客户签收即闭环（人工流转）。结项门禁 `shipment_signed` 读这张表。
 * 已签收 / 已作废的单据不可改也不可删（签收是对客户的交付凭证）。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { shipmentApi } from '@/api/project'
import ShipmentDetailPanel from '../components/ShipmentDetailPanel.vue'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'ShipmentList' })

const NS = 'project.shipment'

const columns: ListColumn[] = [
  { prop: 'shipmentNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'projectNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'customerName', minWidth: 170, showOverflowTooltip: true },
  { prop: 'wbsCode', width: 110 },
  { prop: 'planDate', width: 120 },
  { prop: 'shipDate', width: 120 },
  { prop: 'carrier', minWidth: 150, showOverflowTooltip: true },
  { prop: 'trackingNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'qty', width: 100 },
  { prop: 'weight', width: 110 },
  { prop: 'packageCount', width: 110 },
  { prop: 'signDate', width: 120 },
  { prop: 'signer', minWidth: 120, showOverflowTooltip: true },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 160 },
  { key: 'wbs_code', labelKey: `${NS}.field.wbs_code`, width: 140 },
  { key: 'carrier', labelKey: `${NS}.field.carrier`, width: 160 },
  { key: 'customer_id', labelKey: `${NS}.field.customer_id`, width: 130 },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="shipmentApi"
    perm-prefix="project:shipment"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['signed', 'void']"
    doc-no-prop="shipmentNo"
    :system-fields="['shipment_no']"
  >
    <template #formExtra="{ row, mode, reload }">
      <ShipmentDetailPanel
        v-if="row && mode === 'view' && row.id"
        :key="String(row.id)"
        :row="row"
        :reload="reload"
      />
    </template>
  </LedgerPage>

</template>
