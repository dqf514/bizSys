<script setup lang="ts">
/** 外协（`mes_outsourcing`）：下单 → 加工 → 回厂 → 验收（主四态不变，11 节点子表承载扩展过程）。 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { outsourcingApi, scanOsOverdue } from '@/api/mes'
import OutsourcingDetailPanel from '../components/OutsourcingDetailPanel.vue'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'OutsourcingList' })

const NS = 'mes.outsourcing'
const EXT_NS = 'mes.osExt'
const { t } = useI18n()
const { opts } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'orderNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'projectNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'supplier', minWidth: 180, slot: 'supplier', showOverflowTooltip: true },
  { prop: 'partNo', minWidth: 130, showOverflowTooltip: true },
  { prop: 'qty', width: 90, align: 'right' },
  { prop: 'price', width: 120, align: 'right' },
  { prop: 'promisedDate', width: 120 },
  { prop: 'iqcResult', width: 170, slot: 'iqcResult' },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 180 },
  { key: 'supplier', labelKey: `${NS}.field.supplier`, width: 180 },
  {
    key: 'iqc_result',
    labelKey: `${NS}.field.iqc_result`,
    type: 'select',
    options: opts('iqc_result'),
    width: 150,
  },
])

function iqcLabel(code: unknown): string {
  const c = String(code || '')
  if (!c) return ''
  const optsList = opts('iqc_result')
  const found = optsList.find((o) => o.value === c)
  return found?.label || c
}

async function doScan() {
  try {
    const res = await scanOsOverdue()
    ElMessage.success(t(`${EXT_NS}.scanDone`, { n: res.overdue }))
  } catch {
    /* http notified */
  }
}
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="outsourcingApi"
    perm-prefix="mes:outsourcing"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['accepted']"
    doc-no-prop="orderNo"
    :system-fields="['order_no']"
  >
    <template #toolbar>
      <el-button size="small" plain @click="doScan">{{ t(`${EXT_NS}.scanOverdue`) }}</el-button>
    </template>
    <template #supplier="{ row }">
      <span>{{ row.supplierName ? `${row.supplierName} (${row.supplier})` : row.supplier }}</span>
    </template>
    <template #iqcResult="{ row }">
      <el-tag v-if="row.iqcRealResult" size="small" :type="row.iqcRealResult === 'pass' ? 'success' : row.iqcRealResult === 'concession' ? 'warning' : 'danger'">
        {{ iqcLabel(row.iqcRealResult) }}
      </el-tag>
      <span v-else-if="row.iqcRealStatus">{{ row.iqcRealStatus }}</span>
      <span v-else>{{ iqcLabel(row.iqcResult) || '-' }}</span>
    </template>
    <template #formExtra="{ row, mode, reload }">
      <OutsourcingDetailPanel
        v-if="row && mode === 'view' && row.id"
        :key="String(row.id)"
        :row="row"
        :reload="reload"
      />
    </template>
  </LedgerPage>
</template>
