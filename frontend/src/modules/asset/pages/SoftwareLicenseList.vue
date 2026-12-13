<script setup lang="ts">
/**
 * 软件许可（`ast_software_license`）。
 *
 * **到期是读时状态**：`status` 只有 `active` / `void`，到期与否由后端出参的 `statusHint`
 * 现算（30 天内 → `renew_due`，已过期 → `expired`）。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import CalibDueBadge from '@/modules/asset/components/CalibDueBadge.vue'
import { softwareLicenseApi } from '@/api/asset'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'SoftwareLicenseList' })

const NS = 'asset.softwareLicense'
const { opts, fmt } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'licenseNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'softwareName', minWidth: 160, showOverflowTooltip: true },
  { prop: 'vendor', minWidth: 150, showOverflowTooltip: true },
  { prop: 'licenseType', width: 120, formatter: fmt('licenseType') },
  { prop: 'seats', width: 110, align: 'right' },
  { prop: 'expireDate', width: 120 },
  { prop: 'statusHint', slot: 'statusHint', width: 120 },
  { prop: 'owner', width: 120, showOverflowTooltip: true },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'vendor', labelKey: `${NS}.field.vendor`, width: 160 },
  { key: 'owner', labelKey: `${NS}.field.owner`, width: 150 },
  {
    key: 'license_type',
    labelKey: `${NS}.field.license_type`,
    type: 'select',
    options: opts('license_type'),
    width: 150,
  },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="softwareLicenseApi"
    perm-prefix="asset:softwareLicense"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['void']"
    doc-no-prop="licenseNo"
  >
    <template #statusHint="{ row }">
      <CalibDueBadge :hint="String(row.statusHint || '')" :ns="NS" />
    </template>
  </LedgerPage>
</template>
