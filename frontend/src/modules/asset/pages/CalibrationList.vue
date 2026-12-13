<script setup lang="ts">
/**
 * 计量校准（`ast_calibration`）。
 *
 * **有效期是读时状态**：`status` 只有 `active` / `void`（台账生命周期），到期与否由后端
 * 出参的 `statusHint` 现算（30 天内到期 → `due_soon`，已过期 → `overdue`）。
 * 过期证书会拦住对应机台的工单开工（MES 校准守卫）。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import CalibDueBadge from '@/modules/asset/components/CalibDueBadge.vue'
import { calibrationApi } from '@/api/asset'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'CalibrationList' })

const NS = 'asset.calibration'
const { opts, fmt } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'calibNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'assetNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'assetName', minWidth: 160, showOverflowTooltip: true },
  { prop: 'calibType', width: 120, formatter: fmt('calibType') },
  { prop: 'agency', minWidth: 160, showOverflowTooltip: true },
  { prop: 'calibDate', width: 120 },
  { prop: 'validUntil', width: 120 },
  { prop: 'statusHint', slot: 'statusHint', width: 120 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'asset_no', labelKey: `${NS}.field.asset_no`, width: 170 },
  { key: 'agency', labelKey: `${NS}.field.agency`, width: 160 },
  {
    key: 'calib_type',
    labelKey: `${NS}.field.calib_type`,
    type: 'select',
    options: opts('calib_type'),
    width: 150,
  },
  { key: 'result', labelKey: `${NS}.field.result`, type: 'select', options: opts('result'), width: 150 },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="calibrationApi"
    perm-prefix="asset:calibration"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['void']"
    doc-no-prop="calibNo"
  >
    <template #statusHint="{ row }">
      <CalibDueBadge :hint="String(row.statusHint || '')" :ns="NS" />
    </template>
  </LedgerPage>
</template>
