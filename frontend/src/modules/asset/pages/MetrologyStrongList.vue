<script setup lang="ts">
/**
 * 强检器具与类别标准（0.45.0 B1b）。
 *
 * - 「强检器具」：强制检定（`mandatory=true`）的器具台账，法定周期 / 法定机构对照；
 * - 「类别标准」：20 类法定周期与机构名录（`ast_strong_inspect_standard`），走 Ledger。
 */
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import ListTable from '@/components/list/ListTable.vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import { useListPage } from '@/composables/useListPage'
import { getStrongCounts, getStrongLedger, strongStandardApi } from '@/api/metrology'
import type { ListColumn } from '@/components/list/types'
import type { MetrologyInstrumentRow } from '@/api/types'

defineOptions({ name: 'MetrologyStrongList' })

const NS = 'asset.metrologyStrong'
const { t } = useI18n()
const tab = ref<'ledger' | 'standard'>('ledger')

const columns: ListColumn[] = [
  { prop: 'instrumentNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'instrumentName', minWidth: 160, showOverflowTooltip: true },
  { prop: 'strongCategory', width: 130 },
  { prop: 'measureRange', minWidth: 120, showOverflowTooltip: true },
  { prop: 'accuracy', width: 100 },
  { prop: 'cycleMonths', width: 100 },
  { prop: 'lastDate', width: 115 },
  { prop: 'nextDate', width: 115 },
  { prop: 'status', width: 100, slot: 'status' },
  { prop: 'legalOrg', minWidth: 170, showOverflowTooltip: true },
  { prop: 'agencyName', minWidth: 150, showOverflowTooltip: true },
]

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', label: t('common.action.all'), count: 0 },
  { value: 'qualified', label: t('asset.metrologyInstrument.status.qualified'), count: 0 },
  { value: 'limited', label: t('asset.metrologyInstrument.status.limited'), count: 0 },
  { value: 'stopped', label: t('asset.metrologyInstrument.status.stopped'), count: 0 },
])

const list = useListPage<MetrologyInstrumentRow>({
  fetch: async (params) => {
    const data = await getStrongLedger(params)
    void refreshCounts()
    return data
  },
  defaultStatus: 'all',
})
const { loading, items, query, pagination } = list

async function refreshCounts() {
  await list.loadCounts(() => getStrongCounts(), statusTabs.value)
}

const standardNs = NS

</script>

<template>
  <div class="bs-page bs-page--fill">
    <el-tabs v-model="tab" class="strong-tabs">
      <el-tab-pane :label="t(`${NS}.tabLedger`)" name="ledger">
        <div class="strong-pane">
          <StatusTabs :tabs="statusTabs" :model-value="String(query.status)" @update:model-value="list.setStatus" />
          <ListTable
            :columns="columns"
            :data="items"
            :loading="loading"
            :total="pagination.total"
            :page="pagination.page"
            :size="pagination.size"
            row-key="id"
            @update:page="list.setPage"
            @update:size="list.setSize"
          >
            <template #status="{ row }">
              <el-tag size="small" :type="row.status === 'stopped' ? 'danger' : row.status === 'qualified' ? 'success' : 'warning'">
                {{ t(`asset.metrologyInstrument.status.${row.status}`) }}
              </el-tag>
            </template>
          </ListTable>
        </div>
      </el-tab-pane>
      <el-tab-pane :label="t(`${NS}.tabStandard`)" name="standard">
        <LedgerPage
          :ns="standardNs"
          :api="strongStandardApi"
          perm-prefix="asset:metrologyStrong"
          :columns="[
            { prop: 'categoryCode', minWidth: 140 },
            { prop: 'categoryName', minWidth: 180 },
            { prop: 'examples', minWidth: 220, showOverflowTooltip: true },
            { prop: 'cycleMonths', width: 110 },
            { prop: 'legalOrg', minWidth: 220, showOverflowTooltip: true },
            { prop: 'basis', minWidth: 260, showOverflowTooltip: true },
            { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160 },
          ]"
          :locked-states="['disabled']"
          doc-no-prop="categoryCode"
          :system-fields="['category_code']"
        />
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<style scoped>
.strong-tabs {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.strong-pane {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
</style>
