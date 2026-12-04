<script setup lang="ts">
/**
 * B6 设备台账 / 能耗采集 / 设备预警。
 *
 * 页面结构：统计卡片 + 三个页签（设备台账 / 能耗数据 / 设备预警）。
 * 列表一律走 `components/list/ListTable.vue`（内部适配 ResponsiveTable，窄屏自动降级为卡片流）。
 * 页面根用 `.bs-page .bs-page--fill`，el-tabs 需要撑满剩余高度，表格才能拿到确定高度。
 */
import { computed, onActivated, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import PageHeader from '@/components/common/PageHeader.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useListPage } from '@/composables/useListPage'
import {
  deleteEquipment,
  equipmentCounts,
  getEquipment,
  listEquipmentMetrics,
  listEquipments,
} from '@/api/asset'
import type { Equipment, EquipmentAlert, EquipmentDetail, EquipmentMetric } from '@/api/asset'
import EquipmentAlertDialog from '../components/EquipmentAlertDialog.vue'
import EquipmentAlertHandleDialog from '../components/EquipmentAlertHandleDialog.vue'
import EquipmentDetailDrawer from '../components/EquipmentDetailDrawer.vue'
import EquipmentFormDialog from '../components/EquipmentFormDialog.vue'
import EquipmentMetricDialog from '../components/EquipmentMetricDialog.vue'
import { useEquipmentAlerts } from '../composables/useEquipmentAlerts'

defineOptions({ name: 'EquipmentList' })

const { t } = useI18n()

const activeTab = ref('ledger')

/* ---------------- 口径常量 ---------------- */

const STATUS_OPTIONS = ['idle', 'running', 'maintenance', 'fault', 'scrapped'] as const
const CATEGORY_OPTIONS = ['wind_tunnel', 'cfd', 'machining', 'test', 'other'] as const

function statusOptions() {
  return STATUS_OPTIONS.map((s) => ({ value: s, label: t(`asset.equipment.statusOptions.${s}`) }))
}

function categoryOptions() {
  return CATEGORY_OPTIONS.map((s) => ({ value: s, label: t(`asset.equipment.categoryOptions.${s}`) }))
}

/* ---------------- 统计卡片 ---------------- */

const counts = ref<Record<string, number>>({
  all: 0,
  idle: 0,
  running: 0,
  maintenance: 0,
  fault: 0,
  scrapped: 0,
})

async function loadCounts() {
  try {
    const data = await equipmentCounts()
    counts.value = { ...counts.value, ...(data as unknown as Record<string, number>) }
  } catch {
    /* 统计卡允许为空 */
  }
}

const statCards = computed(() => [
  { key: 'all', label: t('asset.equipment.stat.total'), value: counts.value.all ?? 0, tone: 'total' },
  {
    key: 'running',
    label: t('asset.equipment.stat.running'),
    value: counts.value.running ?? 0,
    tone: 'ok',
  },
  {
    key: 'maintenance',
    label: t('asset.equipment.stat.maintenance'),
    value: counts.value.maintenance ?? 0,
    tone: 'warn',
  },
  { key: 'fault', label: t('asset.equipment.stat.fault'), value: counts.value.fault ?? 0, tone: 'danger' },
])

/* ---------------- 下拉选项 ---------------- */

const equipmentOptions = ref<{ value: number; label: string }[]>([])
const workshopOptions = ref<{ value: string; label: string }[]>([])

async function loadEquipmentOptions() {
  try {
    const data = await listEquipments({ page: 1, size: 200 })
    const items = data.items ?? []
    equipmentOptions.value = items.map((e) => ({
      value: e.id,
      label: `${e.equipmentNo} ${e.name}`,
    }))
    const workshops = Array.from(new Set(items.map((e) => e.workshop).filter(Boolean)))
    workshopOptions.value = workshops.map((w) => ({ value: w, label: w }))
  } catch {
    equipmentOptions.value = []
    workshopOptions.value = []
  }
}

/* ---------------- 页签一：设备台账 ---------------- */

const ledgerSearch = ref<Record<string, any>>({ q: '', status: '', category: '', workshop: '' })

const ledgerFields = computed<SearchField[]>(() => [
  {
    key: 'q',
    labelKey: 'asset.equipment.keyword',
    placeholderKey: 'common.form.placeholderSearch',
    width: 220,
  },
  {
    key: 'status',
    labelKey: 'asset.equipment.status',
    type: 'select',
    width: 150,
    options: statusOptions(),
  },
  {
    key: 'category',
    labelKey: 'asset.equipment.category',
    type: 'select',
    width: 160,
    options: categoryOptions(),
  },
  {
    key: 'workshop',
    labelKey: 'asset.equipment.workshop',
    type: 'select',
    width: 160,
    options: workshopOptions.value,
  },
])

const ledger = useListPage<Equipment>({
  autoLoad: false,
  fetch: async (params) => {
    const data = await listEquipments({
      ...params,
      q: ledgerSearch.value.q || undefined,
      status: ledgerSearch.value.status || 'all',
      filters: {
        category: ledgerSearch.value.category || undefined,
        workshop: ledgerSearch.value.workshop || undefined,
      },
    })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  onLoaded: () => {
    void loadCounts()
  },
})

const ledgerColumns: ListColumn[] = [
  {
    prop: 'equipmentNo',
    labelKey: 'asset.equipment.equipmentNo',
    width: 140,
    fixed: 'left',
    sortable: 'equipment_no',
  },
  { prop: 'name', labelKey: 'asset.equipment.name', minWidth: 160, sortable: 'name' },
  { prop: 'category', labelKey: 'asset.equipment.category', width: 120 },
  { prop: 'model', labelKey: 'asset.equipment.model', width: 130 },
  { prop: 'workshop', labelKey: 'asset.equipment.workshop', width: 130 },
  { prop: 'location', labelKey: 'asset.equipment.location', minWidth: 140 },
  { prop: 'ownerName', labelKey: 'asset.equipment.owner', width: 110 },
  { prop: 'status', labelKey: 'asset.equipment.status', width: 110, sortable: 'status' },
  {
    prop: 'nextMaintainDate',
    labelKey: 'asset.equipment.nextMaintainDate',
    width: 130,
    sortable: 'next_maintain_date',
  },
]

function ledgerActions(row: Equipment): ActionItem[] {
  const acts: ActionItem[] = [{ key: 'detail', tip: 'common.action.detail' }]
  acts.push({ key: 'edit', tip: 'common.action.edit', perm: 'asset:equipment:edit' })
  if (row.status !== 'scrapped') {
    acts.push({
      key: 'metric',
      tip: 'asset.equipment.metric.register',
      icon: 'DataLine',
      perm: 'asset:equipment:metric:create',
    })
  }
  acts.push({ key: 'delete', tip: 'common.action.delete', perm: 'asset:equipment:delete' })
  return acts
}

function onLedgerAction(key: string, row: Equipment) {
  if (key === 'detail') void openDetail(row.id)
  else if (key === 'edit') openEdit(row)
  else if (key === 'metric') openMetricDialog(row.id)
  else if (key === 'delete') void removeEquipment(row)
}

/* ---------------- 页签二：能耗数据 ---------------- */

const metricSearch = ref<Record<string, any>>({ q: '', equipmentId: '', statDate: [] as string[] })

const metricFields = computed<SearchField[]>(() => [
  {
    key: 'q',
    labelKey: 'asset.equipment.keyword',
    placeholderKey: 'common.form.placeholderSearch',
    width: 200,
  },
  {
    key: 'equipmentId',
    labelKey: 'asset.equipment.name',
    type: 'select',
    width: 220,
    options: equipmentOptions.value,
  },
  {
    key: 'statDate',
    labelKey: 'asset.equipment.metric.statDate',
    type: 'daterange',
    width: 260,
  },
])

const metric = useListPage<EquipmentMetric>({
  autoLoad: false,
  fetch: async (params) => {
    const range = metricSearch.value.statDate
    const data = await listEquipmentMetrics({
      ...params,
      q: metricSearch.value.q || undefined,
      filters: {
        equipment_id: metricSearch.value.equipmentId || undefined,
      },
      range: {
        stat_date: Array.isArray(range) && range.length === 2 ? range.join('|') : '',
      },
    })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
})

const metricColumns: ListColumn[] = [
  { prop: 'equipmentName', labelKey: 'asset.equipment.name', minWidth: 160 },
  { prop: 'equipmentNo', labelKey: 'asset.equipment.equipmentNo', width: 130 },
  {
    prop: 'statDate',
    labelKey: 'asset.equipment.metric.statDate',
    width: 120,
    sortable: 'stat_date',
  },
  { prop: 'shift', labelKey: 'asset.equipment.metric.shift', width: 100 },
  {
    prop: 'runHours',
    labelKey: 'asset.equipment.metric.runHours',
    width: 110,
    align: 'right',
    sortable: 'run_hours',
  },
  {
    prop: 'downtimeHours',
    labelKey: 'asset.equipment.metric.downtimeHours',
    width: 110,
    align: 'right',
  },
  {
    prop: 'energy',
    labelKey: 'asset.equipment.metric.energy',
    width: 130,
    align: 'right',
    sortable: 'energy',
  },
  {
    prop: 'outputQty',
    labelKey: 'asset.equipment.metric.outputQty',
    width: 100,
    align: 'right',
  },
  { prop: 'source', labelKey: 'asset.equipment.metric.source', width: 120 },
]

/* ---------------- 页签三：设备预警 ---------------- */

const {
  alertSearch,
  alertFields,
  alertTabs,
  alertColumns,
  alert,
  alertActions,
  onAlertAction,
  scanning,
  scanAlerts,
  resetAlertSearch,
  ruleOptions,
  levelOptions,
} = useEquipmentAlerts({ equipmentOptions, onHandleAlert: openHandleDialog })

/* ---------------- 设备表单 ---------------- */

const formVisible = ref(false)
const editingRow = ref<Equipment | null>(null)

function openCreate() {
  editingRow.value = null
  formVisible.value = true
}

function openEdit(row: Equipment) {
  editingRow.value = row
  formVisible.value = true
}

function onFormSaved() {
  ledger.refresh()
  void loadEquipmentOptions()
}

async function removeEquipment(row: Equipment) {
  try {
    await ElMessageBox.confirm(t('common.message.deleteConfirm'), t('common.action.confirm'), {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await deleteEquipment(row.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    ledger.refresh()
    void loadEquipmentOptions()
  } catch {
    /* http 层已提示 */
  }
}

/* ---------------- 能耗登记 ---------------- */

const metricVisible = ref(false)
const metricSeedId = ref<number | null>(null)

function openMetricDialog(equipmentId?: number) {
  metricSeedId.value = equipmentId ?? null
  metricVisible.value = true
}

function onMetricSaved() {
  metric.refresh()
  ledger.refresh()
}

/* ---------------- 预警登记 ---------------- */

const alertVisible = ref(false)

function openAlertDialog() {
  alertVisible.value = true
}

function onAlertSaved() {
  alert.refresh()
}

/* ---------------- 预警处理 ---------------- */

const handleVisible = ref(false)
const handleRow = ref<EquipmentAlert | null>(null)

function openHandleDialog(row: EquipmentAlert) {
  handleRow.value = row
  handleVisible.value = true
}

function onHandleSaved() {
  alert.refresh()
}

/* ---------------- 详情抽屉 ---------------- */

const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref<EquipmentDetail | null>(null)

async function openDetail(id: number) {
  detailVisible.value = true
  detailLoading.value = true
  try {
    detail.value = await getEquipment(id)
  } catch {
    detail.value = null
  } finally {
    detailLoading.value = false
  }
}

/* ---------------- 加载与切换 ---------------- */

onMounted(() => {
  void ledger.load()
  void loadCounts()
  void loadEquipmentOptions()
})

let firstActivation = true
onActivated(() => {
  if (firstActivation) {
    firstActivation = false
    return
  }
  if (activeTab.value === 'metric') void metric.load()
  else if (activeTab.value === 'alert') void alert.load()
  else void ledger.load()
})

const metricLoaded = ref(false)
const alertLoaded = ref(false)

watch(activeTab, (tab) => {
  if (tab === 'metric' && !metricLoaded.value) {
    metricLoaded.value = true
    void metric.load()
  }
  if (tab === 'alert' && !alertLoaded.value) {
    alertLoaded.value = true
    void alert.load()
  }
})
</script>

<template>
  <div class="bs-page bs-page--fill equipment-page">
    <PageHeader :title="t('asset.equipment.title')">
      <template #actions>
        <el-button v-permission="'asset:equipment:create'" type="primary" @click="openCreate">
          {{ t('asset.equipment.create') }}
        </el-button>
      </template>
    </PageHeader>

    <div class="stat-row">
      <div v-for="card in statCards" :key="card.key" class="stat-card" :class="`stat-card--${card.tone}`">
        <div class="stat-label">{{ card.label }}</div>
        <div class="stat-value">{{ card.value }}</div>
      </div>
    </div>

    <el-tabs v-model="activeTab" class="equipment-tabs">
      <!-- 设备台账 -->
      <el-tab-pane :label="t('asset.equipment.tabs.ledger')" name="ledger">
        <div class="tab-pane">
          <div class="pane-search">
            <SearchBar
              v-model="ledgerSearch"
              :fields="ledgerFields"
              @search="ledger.search()"
              @reset="ledgerSearch = { q: '', status: '', category: '', workshop: '' }; ledger.reset()"
            />
          </div>
          <div class="pane-table">
            <ListTable
              :columns="ledgerColumns"
              :data="ledger.items.value"
              :loading="ledger.loading.value"
              :total="ledger.total.value"
              :page="Number(ledger.query.page)"
              :size="Number(ledger.query.size)"
              row-key="id"
              @update:page="ledger.setPage"
              @update:size="ledger.setSize"
              @sort-change="ledger.onSortChange"
            >
              <template #equipmentNo="{ row }">
                <el-button link type="primary" @click="openDetail(row.id)">{{ row.equipmentNo }}</el-button>
              </template>
              <template #category="{ row }">{{ row.categoryText || '-' }}</template>
              <template #status="{ row }">
                <StatusTag :status="String(row.status)" i18n-prefix="asset.equipment.statusOptions" />
              </template>
              <template #extraColumns>
                <el-table-column
                  :label="t('common.action.operate')"
                  width="170"
                  fixed="right"
                  align="center"
                  header-align="center"
                >
                  <template #default="{ row }">
                    <ActionBar
                      :actions="ledgerActions(row)"
                      @select="(k) => onLedgerAction(k, row)"
                    />
                  </template>
                </el-table-column>
              </template>
            </ListTable>
          </div>
        </div>
      </el-tab-pane>

      <!-- 能耗数据 -->
      <el-tab-pane :label="t('asset.equipment.tabs.metric')" name="metric">
        <div class="tab-pane">
          <div class="pane-search">
            <SearchBar
              v-model="metricSearch"
              :fields="metricFields"
              @search="metric.search()"
              @reset="metricSearch = { q: '', equipmentId: '', statDate: [] }; metric.reset()"
            />
          </div>
          <div class="pane-toolbar">
            <el-button
              v-permission="'asset:equipment:metric:create'"
              type="primary"
              @click="openMetricDialog()"
            >
              {{ t('asset.equipment.metric.register') }}
            </el-button>
          </div>
          <div class="pane-table">
            <ListTable
              :columns="metricColumns"
              :data="metric.items.value"
              :loading="metric.loading.value"
              :total="metric.total.value"
              :page="Number(metric.query.page)"
              :size="Number(metric.query.size)"
              row-key="id"
              @update:page="metric.setPage"
              @update:size="metric.setSize"
              @sort-change="metric.onSortChange"
            >
              <template #shift="{ row }">{{ row.shiftText || '-' }}</template>
              <template #source="{ row }">{{ row.sourceText || '-' }}</template>
            </ListTable>
          </div>
        </div>
      </el-tab-pane>

      <!-- 设备预警 -->
      <el-tab-pane :label="t('asset.equipment.tabs.alert')" name="alert">
        <div class="tab-pane">
          <div class="pane-toolbar pane-toolbar--tabs">
            <StatusTabs
              :tabs="alertTabs"
              :model-value="String(alert.query.status)"
              @update:model-value="alert.setStatus($event)"
            />
          </div>
          <div class="pane-search">
            <SearchBar
              v-model="alertSearch"
              :fields="alertFields"
              @search="alert.search()"
              @reset="resetAlertSearch()"
            />
          </div>
          <div class="pane-toolbar">
            <el-button v-permission="'asset:equipment:alert:create'" :loading="scanning" @click="scanAlerts">
              {{ t('asset.equipment.alert.scan') }}
            </el-button>
            <el-button v-permission="'asset:equipment:alert:create'" @click="openAlertDialog">
              {{ t('asset.equipment.alert.register') }}
            </el-button>
            <span class="pane-tip">{{ t('asset.equipment.alert.scanTip') }}</span>
          </div>
          <div class="pane-table">
            <ListTable
              :columns="alertColumns"
              :data="alert.items.value"
              :loading="alert.loading.value"
              :total="alert.total.value"
              :page="Number(alert.query.page)"
              :size="Number(alert.query.size)"
              row-key="id"
              @update:page="alert.setPage"
              @update:size="alert.setSize"
              @sort-change="alert.onSortChange"
            >
              <template #ruleType="{ row }">{{ row.ruleTypeText || '-' }}</template>
              <template #level="{ row }">
                <StatusTag :status="String(row.level)" i18n-prefix="asset.equipment.alert.levelOptions" />
              </template>
              <template #status="{ row }">
                <StatusTag :status="String(row.status)" i18n-prefix="asset.equipment.alert.statusOptions" />
              </template>
              <template #extraColumns>
                <el-table-column
                  :label="t('common.action.operate')"
                  width="120"
                  fixed="right"
                  align="center"
                  header-align="center"
                >
                  <template #default="{ row }">
                    <ActionBar
                      :actions="alertActions(row)"
                      @select="(k) => onAlertAction(k, row)"
                    />
                  </template>
                </el-table-column>
              </template>
            </ListTable>
          </div>
        </div>
      </el-tab-pane>
    </el-tabs>
  </div>

  <!-- 设备表单 -->
  <EquipmentFormDialog
    v-model:visible="formVisible"
    :row="editingRow"
    :status-options="statusOptions()"
    :category-options="categoryOptions()"
    @saved="onFormSaved"
  />

  <!-- 能耗登记 -->
  <EquipmentMetricDialog
    v-model:visible="metricVisible"
    :equipment-id="metricSeedId"
    :equipment-options="equipmentOptions"
    @saved="onMetricSaved"
  />

  <!-- 预警登记 -->
  <EquipmentAlertDialog
    v-model:visible="alertVisible"
    :equipment-options="equipmentOptions"
    :rule-options="ruleOptions()"
    :level-options="levelOptions()"
    @saved="onAlertSaved"
  />

  <!-- 预警处理 -->
  <EquipmentAlertHandleDialog
    v-model:visible="handleVisible"
    :row="handleRow"
    @saved="onHandleSaved"
  />

  <!-- 设备详情 -->
  <EquipmentDetailDrawer
    v-model:visible="detailVisible"
    :loading="detailLoading"
    :detail="detail"
  />
</template>

<style scoped>
.stat-row {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: var(--bs-space-2);
  flex-shrink: 0;
}

.stat-card {
  padding: var(--bs-space-3);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
}

.stat-label {
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-secondary);
}

.stat-value {
  margin-top: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-xl);
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.stat-card--ok .stat-value {
  color: var(--bs-color-semantic-success);
}

.stat-card--warn .stat-value {
  color: var(--bs-color-semantic-warning);
}

.stat-card--danger .stat-value {
  color: var(--bs-color-semantic-danger);
}

.equipment-tabs {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.equipment-tabs :deep(.el-tabs__header) {
  flex-shrink: 0;
  margin-bottom: var(--bs-space-2);
}

.equipment-tabs :deep(.el-tabs__content) {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

.equipment-tabs :deep(.el-tab-pane) {
  height: 100%;
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}

.tab-pane {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}

.pane-search {
  flex-shrink: 0;
  padding: var(--bs-space-2) var(--bs-layout-content-padding);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
}

.pane-toolbar {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  flex-shrink: 0;
}

.pane-toolbar--tabs {
  padding: 0 var(--bs-layout-content-padding);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
}

.pane-toolbar--tabs :deep(.status-tabs) {
  border-bottom: none;
}

.pane-tip {
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-muted);
}

.pane-table {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
</style>
