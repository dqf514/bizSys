<script setup lang="ts">
/**
 * 环境监测记录（`ehs_env_record`）。
 *
 * 监测点位是**物理标识**，所以这张台账**不发号**：记录的唯一性由
 * 「点位 + 日期 + 班次」复合唯一键保证。确认后即成证据（锁定），退回补录后可再改。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { envRecordApi } from '@/api/ehs'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'EnvRecordList' })

const NS = 'ehs.env'
const { opts, fmt } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'pointCode', minWidth: 150, showOverflowTooltip: true },
  { prop: 'zone', minWidth: 150, showOverflowTooltip: true },
  { prop: 'zoneLevel', width: 110, formatter: fmt('zoneLevel') },
  { prop: 'recordDate', width: 120 },
  { prop: 'shift', width: 100, formatter: fmt('shift') },
  { prop: 'temperature', width: 110 },
  { prop: 'humidity', width: 110 },
  { prop: 'dust', width: 110 },
  { prop: 'noise', width: 110 },
  { prop: 'illuminance', width: 110 },
  { prop: 'result', width: 110, formatter: fmt('result') },
  { prop: 'recorder', minWidth: 120, showOverflowTooltip: true },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'point_code', labelKey: `${NS}.field.point_code`, width: 160 },
  { key: 'zone', labelKey: `${NS}.field.zone`, width: 150 },
  {
    key: 'zone_level',
    labelKey: `${NS}.field.zone_level`,
    type: 'select',
    options: opts('zone_level'),
    width: 140,
  },
  { key: 'shift', labelKey: `${NS}.field.shift`, type: 'select', options: opts('shift'), width: 130 },
  { key: 'result', labelKey: `${NS}.field.result`, type: 'select', options: opts('result'), width: 130 },
  { key: 'recorder', labelKey: `${NS}.field.recorder`, width: 150 },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="envRecordApi"
    perm-prefix="ehs:env"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['confirmed']"
    doc-no-prop="pointCode"
  />
</template>
