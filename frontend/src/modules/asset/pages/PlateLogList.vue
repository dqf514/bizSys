<script setup lang="ts">
/**
 * 铸铁平台（`ast_plate_log`）。
 *
 * 停用的平台不能安排转台作业（后端守卫）；被转台作业引用的平台不允许删除。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { plateLogApi } from '@/api/asset'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'PlateLogList' })

const NS = 'asset.plateLog'

const columns: ListColumn[] = [
  { prop: 'plateNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'plateName', minWidth: 160, showOverflowTooltip: true },
  { prop: 'spec', minWidth: 140, showOverflowTooltip: true },
  { prop: 'workshop', width: 130, showOverflowTooltip: true },
  { prop: 'location', minWidth: 140, showOverflowTooltip: true },
  { prop: 'precisionGrade', width: 120 },
  { prop: 'verifyDate', width: 120 },
  { prop: 'nextVerifyDate', width: 130 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'workshop', labelKey: `${NS}.field.workshop`, width: 160 },
  { key: 'precision_grade', labelKey: `${NS}.field.precision_grade`, width: 150 },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="plateLogApi"
    perm-prefix="asset:plateLog"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['disabled']"
    doc-no-prop="plateNo"
    related-kind="ast_plate_log"
  />
</template>
