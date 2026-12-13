<script setup lang="ts">
/** 油泥材料（`mes_clay_material`）：牌号 + 批号 + 库存与回收率，复检 / 停用走流转。 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { clayMaterialApi } from '@/api/mes'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'ClayMaterialList' })

const NS = 'mes.clayMaterial'

const columns: ListColumn[] = [
  { prop: 'materialGrade', minWidth: 150, showOverflowTooltip: true },
  { prop: 'lotNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'stockKg', width: 120, align: 'right' },
  { prop: 'recycleRate', width: 120, align: 'right' },
  { prop: 'supplier', minWidth: 160, showOverflowTooltip: true },
  { prop: 'inDate', width: 120 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'supplier', labelKey: `${NS}.field.supplier`, width: 180 },
  { key: 'lot_no', labelKey: `${NS}.field.lot_no`, width: 180 },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="clayMaterialApi"
    perm-prefix="mes:clayMaterial"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['disabled']"
    doc-no-prop="materialGrade"
  />
</template>
