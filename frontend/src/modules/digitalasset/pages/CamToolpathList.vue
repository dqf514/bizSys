<script setup lang="ts">
/**
 * CAM 刀路（`das_cam_toolpath`）。
 *
 * 刀路编号**手填必填**（工件编码，不走编号规则）；引用数模时 `(资产码, 版本号)` 组合必须存在。
 * 「校验通过」要求行程 / 碰撞 / 过切三项检查都是通过 —— 由后端守卫拦。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { camToolpathApi } from '@/api/digitalasset'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'CamToolpathList' })

const NS = 'digitalasset.toolpath'

const columns: ListColumn[] = [
  { prop: 'toolpathNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'assetId', minWidth: 140, showOverflowTooltip: true },
  { prop: 'assetRevision', width: 110 },
  { prop: 'machineId', width: 120, showOverflowTooltip: true },
  { prop: 'toolNo', width: 110, showOverflowTooltip: true },
  { prop: 'travelLimitCheck', width: 120 },
  { prop: 'collisionCheck', width: 120 },
  { prop: 'overcutCheck', width: 110 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'asset_id', labelKey: `${NS}.field.asset_id`, width: 180 },
  { key: 'machine_id', labelKey: `${NS}.field.machine_id`, width: 160 },
  { key: 'tool_no', labelKey: `${NS}.field.tool_no`, width: 160 },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="camToolpathApi"
    perm-prefix="digitalasset:toolpath"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['released', 'void']"
    doc-no-prop="toolpathNo"
    related-kind="das_cam_toolpath"
  />
</template>
