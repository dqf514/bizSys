<script setup lang="ts">
/**
 * 危化品台账（`ehs_chemical`）。
 *
 * **低库存是读时状态**：`status` 只有 `normal` / `disabled`（台账生命周期），
 * 库存低于安全库存时由后端出参的 `statusHint='low'` 现算（不落库、没有状态列）。
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { chemicalApi } from '@/api/ehs'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'ChemicalList' })

const NS = 'ehs.chemical'
const { t, te } = useI18n()
const { opts, fmt } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'chemicalCode', minWidth: 150, showOverflowTooltip: true },
  { prop: 'name', minWidth: 170, showOverflowTooltip: true },
  { prop: 'casNo', width: 130 },
  { prop: 'category', width: 120, formatter: fmt('category') },
  { prop: 'storageLocation', minWidth: 160, showOverflowTooltip: true },
  { prop: 'stockQty', width: 110 },
  { prop: 'safetyStock', width: 110 },
  { prop: 'statusHint', slot: 'statusHint', width: 120 },
  { prop: 'expireDate', width: 120 },
  { prop: 'owner', minWidth: 120, showOverflowTooltip: true },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'chemical_code', labelKey: `${NS}.field.chemical_code`, width: 160 },
  {
    key: 'category',
    labelKey: `${NS}.field.category`,
    type: 'select',
    options: opts('category'),
    width: 150,
  },
  { key: 'storage_location', labelKey: `${NS}.field.storage_location`, width: 170 },
  { key: 'owner', labelKey: `${NS}.field.owner`, width: 150 },
])

function hintLabel(hint: unknown): string {
  const code = String(hint ?? '')
  if (!code) return ''
  const key = `${NS}.hint.${code}`
  return te(key) ? t(key) : code
}
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="chemicalApi"
    perm-prefix="ehs:chemical"
    :columns="columns"
    :search-fields="searchFields"
    doc-no-prop="chemicalCode"
  >
    <template #statusHint="{ row }">
      <el-tag v-if="row.statusHint" size="small" type="danger" effect="light" round>
        {{ hintLabel(row.statusHint) }}
      </el-tag>
      <span v-else>-</span>
    </template>
  </LedgerPage>
</template>
