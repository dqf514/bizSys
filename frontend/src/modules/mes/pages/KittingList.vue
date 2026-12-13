<script setup lang="ts">
/** 齐套检查（`mes_kitting`）：齐套就绪后由联动按 BOM 批量建工单。 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { kittingApi } from '@/api/mes'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'KittingList' })

const NS = 'mes.kitting'

const columns: ListColumn[] = [
  { prop: 'kittingNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'planNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'projectNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'checker', width: 110, showOverflowTooltip: true },
  { prop: 'checkDate', width: 120 },
  { prop: 'shortageList', minWidth: 200, showOverflowTooltip: true },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 180 },
  { key: 'plan_no', labelKey: `${NS}.field.plan_no`, width: 180 },
  { key: 'checker', labelKey: `${NS}.field.checker`, width: 150 },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="kittingApi"
    perm-prefix="mes:kitting"
    :columns="columns"
    :search-fields="searchFields"
    doc-no-prop="kittingNo"
    :system-fields="['kitting_no']"
  />
</template>
