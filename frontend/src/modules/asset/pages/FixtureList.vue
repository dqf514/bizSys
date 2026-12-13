<script setup lang="ts">
/**
 * 工装夹具（`ast_fixture`）。
 *
 * **寿命占用是读时状态**：`lifeRate` / `lifeHint` 由后端按 `used_count / life_uses` 现算，
 * 库里不落。超过额定次数的工装不能再验证投用（后端守卫），只能报废。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import LifeBar from '@/modules/asset/components/LifeBar.vue'
import { fixtureApi } from '@/api/asset'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'FixtureList' })

const NS = 'asset.fixture'
const { opts, fmt } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'fixtureNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'fixtureName', minWidth: 160, showOverflowTooltip: true },
  { prop: 'fixtureType', width: 110, formatter: fmt('fixtureType') },
  { prop: 'partNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'workshop', width: 130, showOverflowTooltip: true },
  { prop: 'lifeUses', width: 120, align: 'right' },
  { prop: 'usedCount', width: 110, align: 'right' },
  { prop: 'lifeRate', slot: 'lifeRate', minWidth: 200 },
  { prop: 'nextVerifyDate', width: 130 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'part_no', labelKey: `${NS}.field.part_no`, width: 170 },
  { key: 'workshop', labelKey: `${NS}.field.workshop`, width: 150 },
  {
    key: 'fixture_type',
    labelKey: `${NS}.field.fixture_type`,
    type: 'select',
    options: opts('fixture_type'),
    width: 150,
  },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="fixtureApi"
    perm-prefix="asset:fixture"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['scrapped']"
    doc-no-prop="fixtureNo"
  >
    <template #lifeRate="{ row }">
      <LifeBar
        :rate="row.lifeRate === null || row.lifeRate === undefined ? null : Number(row.lifeRate)"
        :hint="String(row.lifeHint || '')"
        :ns="NS"
      />
    </template>
  </LedgerPage>
</template>
