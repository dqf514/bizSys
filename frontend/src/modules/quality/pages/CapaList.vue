<script setup lang="ts">
/**
 * 纠正预防措施 CAPA（`qms_capa`，8D）。
 *
 * **验证通过才能结案**（后端 `close` 边的守卫）；8D 八个字段在详情态由 `Capa8dPanel`
 * 按 D1–D8 顺序收成一屏，编辑仍在弹窗表单里做。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import Capa8dPanel from '@/modules/quality/components/Capa8dPanel.vue'
import { capaApi } from '@/api/quality'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'CapaList' })

const NS = 'quality.capa'
const { opts, fmt } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'capaNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'ncrNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'projectNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'sourceType', width: 120, formatter: fmt('sourceType') },
  { prop: 'owner', width: 120, showOverflowTooltip: true },
  { prop: 'dueDate', width: 120 },
  { prop: 'verifyResult', width: 110, formatter: fmt('verifyResult') },
  { prop: 'verifyDate', width: 120 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'ncr_no', labelKey: `${NS}.field.ncr_no`, width: 180 },
  { key: 'owner', labelKey: `${NS}.field.owner`, width: 150 },
  {
    key: 'source_type',
    labelKey: `${NS}.field.source_type`,
    type: 'select',
    options: opts('source_type'),
    width: 150,
  },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="capaApi"
    perm-prefix="quality:capa"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['closed']"
    doc-no-prop="capaNo"
    related-kind="qms_capa"
    :system-fields="['capa_no']"
  >
    <template #formExtra="{ row, mode }">
      <Capa8dPanel v-if="mode === 'view' && row" :row="row" />
    </template>
  </LedgerPage>
</template>
