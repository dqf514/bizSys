<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import ExportButton from '@/components/list/ExportButton.vue'
import SampleLifecyclePanel from '../components/SampleLifecyclePanel.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useListPage } from '@/composables/useListPage'
import { listSamples, sampleCounts, exportSamples, sampleMovements } from '@/api/task'
import type { SampleRow, SampleMovement } from '@/api/types'

defineOptions({ name: 'SampleList' })

const { t } = useI18n()
const route = useRoute()
const router = useRouter()

// 深链互跳：/task/samples?q=<样品编号>（出入库单详情跳转过来）
const searchModel = ref<Record<string, any>>({ q: String(route.query.q || '') })
const searchFields: SearchField[] = [
  { key: 'q', labelKey: 'task.sample.searchQ', placeholderKey: 'task.sample.placeholderQ', width: 260 },
]

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'common.action.all', count: 0 },
  { value: 'in', labelKey: 'task.sample.stockIn', count: 0 },
  { value: 'out', labelKey: 'task.sample.stockOut', count: 0 },
])

async function loadCounts() {
  try {
    const counts = (await sampleCounts()) ?? {}
    for (const tab of statusTabs.value) {
      tab.count = counts[tab.value] ?? 0
    }
  } catch {
    /* counts optional */
  }
}

const list = useListPage<SampleRow>({
  fetch: async (params) => {
    const data = await listSamples({ ...params, q: searchModel.value.q || undefined })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  exportFn: (params) => exportSamples({ ...params, q: searchModel.value.q || undefined }),
  defaultStatus: 'all',
  onLoaded: () => {
    void loadCounts()
  },
})

const columns: ListColumn[] = [
  { prop: 'sampleNo', labelKey: 'task.sample.sampleNo', width: 170, fixed: 'left', sortable: 'sample_no' },
  { prop: 'name', labelKey: 'task.sample.name', minWidth: 140, sortable: 'name' },
  { prop: 'model', labelKey: 'task.sample.model', width: 120 },
  { prop: 'vin', labelKey: 'task.sample.vin', width: 160 },
  { prop: 'taskNo', labelKey: 'task.sample.task', width: 150, sortable: 'task_no' },
  { prop: 'prototypeCode', labelKey: 'task.sample.prototype', width: 140 },
  { prop: 'customerName', labelKey: 'task.sample.customer', minWidth: 140, sortable: 'customer_name' },
  { prop: 'sampleDate', labelKey: 'task.sample.sampleDate', width: 110, sortable: 'sample_date' },
  { prop: 'inStock', labelKey: 'task.sample.inStock', width: 90, sortable: 'in_stock' },
  { prop: 'createTime', labelKey: 'task.sample.createTime', width: 160, sortable: 'create_time' },
]

function openTask(row: SampleRow) {
  router.push(`/task/tasks/${row.taskId}`)
}

function openStockOrder(row: SampleRow) {
  if (!row.pendingOrder) return
  router.push({ path: '/procurement/stock', query: { detail: row.pendingOrder.id } })
}

function pendingLabel(row: SampleRow) {
  return row.pendingOrder?.orderType === 'in' ? t('task.sample.pendingIn') : t('task.sample.pendingOut')
}

function rowActions(row: SampleRow): ActionItem[] {
  const acts: ActionItem[] = [
    { key: 'goTask', tip: 'task.sample.goTask', icon: 'Position' },
    { key: 'movements', tip: 'task.sample.movements', icon: 'DataLine' },
    { key: 'lifecycle', tip: 'task.sample.lifecycle.title', icon: 'EditPen' },
  ]
  if (row.pendingOrder) acts.push({ key: 'goStockOrder', tip: 'task.sample.goStockOrder', icon: 'Tickets' })
  return acts
}

const lifecycleDrawer = ref({ visible: false, sampleId: 0 })
function openLifecycle(row: SampleRow) {
  lifecycleDrawer.value = { visible: true, sampleId: row.id }
}

function onRowAction(key: string, row: SampleRow) {
  if (key === 'lifecycle') { openLifecycle(row); return }
  if (key === 'goStockOrder') openStockOrder(row)
  else if (key === 'movements') void openMovements(row)
  else openTask(row)
}

/* ---------- 流转轨迹抽屉 ---------- */
const movementVisible = ref(false)
const movementLoading = ref(false)
const movementItems = ref<SampleMovement[]>([])
const movementPrototypeCode = ref('')
const movementSampleNo = ref('')

function sourceLabel(row: SampleMovement) {
  return t(`common.sampleMovement.source_${row.source}`)
}

function actionLabel(row: SampleMovement) {
  return t(`common.sampleMovement.action_${row.action}`)
}

async function openMovements(row: SampleRow) {
  movementVisible.value = true
  movementLoading.value = true
  movementItems.value = []
  movementSampleNo.value = row.sampleNo || ''
  movementPrototypeCode.value = row.prototypeCode || ''
  try {
    const data = await sampleMovements(row.id)
    movementItems.value = data.items ?? []
    movementPrototypeCode.value = data.prototypeCode || ''
  } catch {
    movementItems.value = []
  } finally {
    movementLoading.value = false
  }
}
</script>

<template>
  <ListPage :title="t('task.sample.title')" :loading="list.loading.value">
    <template #actions>
      <ExportButton v-permission="'task:sample:list:export'" :export-fn="() => list.exportList()" />
    </template>

    <template #searchBar>
      <SearchBar
        v-model="searchModel"
        :fields="searchFields"
        @search="list.search()"
        @reset="searchModel = { q: '' }; list.reset()"
      />
    </template>

    <template #statusTabs>
      <StatusTabs
        :tabs="statusTabs"
        :model-value="String(list.query.status)"
        @update:model-value="list.setStatus($event)"
      />
    </template>

    <template #table>
      <ListTable
        :columns="columns"
        :data="list.items.value"
        :loading="list.loading.value"
        :total="list.total.value"
        :page="Number(list.query.page)"
        :size="Number(list.query.size)"
        row-key="id"
        @update:page="list.setPage"
        @update:size="list.setSize"
        @sort-change="list.onSortChange"
      >
        <template #inStock="{ row }">
          <StatusTag :status="String(row.inStock)" i18n-prefix="task.sample.stock" />
          <el-tag v-if="row.pendingOrder" size="small" type="warning" class="pending-tag">
            {{ pendingLabel(row) }}
          </el-tag>
        </template>
        <template #taskNo="{ row }">
          <el-button link type="primary" @click="openTask(row)">
            {{ row.taskNo || '-' }}
          </el-button>
        </template>
        <template #prototypeCode="{ row }">
          {{ row.prototypeCode || '-' }}
        </template>
        <template #extraColumns>
          <el-table-column :label="t('common.action.operate')" width="120" fixed="right" align="center" header-align="center">
            <template #default="{ row }">
              <ActionBar
                :actions="rowActions(row)"
                @select="(k) => onRowAction(k, row)"
              />
            </template>
          </el-table-column>
        </template>
      </ListTable>
    </template>
  </ListPage>

  <el-drawer v-model="movementVisible" size="var(--bs-layout-drawer-lg)">
    <template #header>
      <div class="drawer-header">
        <span class="drawer-title">{{ t('task.sample.movements') }}</span>
        <el-tag v-if="movementSampleNo" size="small" effect="light">{{ movementSampleNo }}</el-tag>
        <el-tag v-if="movementPrototypeCode" size="small" type="success" effect="light">
          {{ movementPrototypeCode }}
        </el-tag>
      </div>
    </template>
    <div class="drawer-body">
      <el-table
        v-loading="movementLoading"
        :data="movementItems"
        :empty-text="t('common.sampleMovement.empty')"
        border
        stripe
        size="small"
      >
        <el-table-column :label="t('common.sampleMovement.at')" prop="at" width="160" />
        <el-table-column :label="t('common.sampleMovement.source')" width="110">
          <template #default="{ row }">{{ sourceLabel(row) }}</template>
        </el-table-column>
        <el-table-column :label="t('common.sampleMovement.action')" width="100">
          <template #default="{ row }">{{ actionLabel(row) }}</template>
        </el-table-column>
        <el-table-column :label="t('common.sampleMovement.refNo')" prop="refNo" min-width="140" />
        <el-table-column :label="t('common.sampleMovement.sampleNo')" prop="sampleNo" min-width="140" />
        <el-table-column :label="t('common.sampleMovement.operator')" prop="operatorName" width="110" />
        <el-table-column :label="t('common.sampleMovement.counterparty')" prop="counterparty" width="110" />
        <el-table-column :label="t('common.sampleMovement.remark')" prop="remark" min-width="160" />
      </el-table>
    </div>
  </el-drawer>
  <el-drawer
    v-model="lifecycleDrawer.visible"
    :title="t('task.sample.lifecycle.title')"
    size="var(--bs-layout-drawer-sm)"
    append-to-body
    destroy-on-close
  >
    <SampleLifecyclePanel :sample-id="lifecycleDrawer.sampleId" />
  </el-drawer>
</template>

<style scoped>
.pending-tag {
  margin-left: var(--bs-space-1);
}

.drawer-header {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
}

.drawer-title {
  font-size: var(--bs-typography-font-size-lg);
  font-weight: 600;
}

.drawer-body {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}
</style>
