<script setup lang="ts">
/**
 * 合格计量 / 检测机构名录（`ast_metrology_agency`，0.45.0）。
 *
 * 送检时机构必须在本名录且 `status=active`、资质未过期（后端 `97017` 兜底）。
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { agencyApi } from '@/api/metrology'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'MetrologyAgencyList' })

const NS = 'asset.metrologyAgency'
const { t } = useI18n()
const { opts } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'code', minWidth: 140, showOverflowTooltip: true },
  { prop: 'name', minWidth: 180, showOverflowTooltip: true },
  { prop: 'typeText', width: 110 },
  { prop: 'qualTypeText', width: 110 },
  { prop: 'qualNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'qualValidTo', width: 130 },
  { prop: 'qualState', slot: 'qualState', width: 110 },
  { prop: 'rating', width: 80 },
  { prop: 'contact', width: 110, showOverflowTooltip: true },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'name', labelKey: `${NS}.field.name`, width: 180 },
  { key: 'qual_no', labelKey: `${NS}.field.qual_no`, width: 180 },
  {
    key: 'type',
    labelKey: `${NS}.field.type`,
    type: 'select',
    options: opts('type'),
    width: 140,
  },
])

function qualTagType(state: string): 'success' | 'warning' | 'danger' | 'info' {
  if (state === 'valid') return 'success'
  if (state === 'expiring') return 'warning'
  if (state === 'expired') return 'danger'
  return 'info'
}
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="agencyApi"
    perm-prefix="asset:metrologyAgency"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['disabled']"
    doc-no-prop="code"
    :system-fields="['code']"
  >
    <template #qualState="{ row }">
      <el-tag size="small" :type="qualTagType(String(row.qualState || ''))">
        {{ t(`${NS}.qualState.${row.qualState || 'none'}`) }}
      </el-tag>
    </template>
  </LedgerPage>
</template>
