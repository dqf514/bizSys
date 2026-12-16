<script setup lang="ts">
/** 安全巡检管理（B8 / CSV 24）：巡检计划 → 巡检记录（异常自动生成隐患）→ 隐患整改闭环。 */
import { onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/common/PageHeader.vue'
import { useListPage } from '@/composables/useListPage'
import type { ListQuery } from '@/api/types'
import {
  closeSafetyInspection,
  deleteSafetyInspection,
  deleteSafetyPlan,
  getSafetyBoard,
  listSafetyHazards,
  listSafetyInspections,
  listSafetyPlans,
  type SafetyBoard,
  type SafetyHazard,
  type SafetyInspection,
  type SafetyPlan,
} from '@/api/safety'
import PlanTab from '../components/PlanTab.vue'
import InspectionTab from '../components/InspectionTab.vue'
import HazardTab from '../components/HazardTab.vue'
import PlanFormDialog from '../components/PlanFormDialog.vue'
import InspectionFormDialog from '../components/InspectionFormDialog.vue'
import HazardFormDialog from '../components/HazardFormDialog.vue'
import HazardRectifyDialog from '../components/HazardRectifyDialog.vue'
import HazardVerifyDialog from '../components/HazardVerifyDialog.vue'
import { useSafetyCounts } from '../composables/useSafetyCounts'

defineOptions({ name: 'InspectionList' })

const { t } = useI18n()

/* ---------------- 统计看板 ---------------- */
const board = ref<SafetyBoard | null>(null)

async function loadBoard() {
  try {
    board.value = await getSafetyBoard()
  } catch {
    /* http 层已提示 */
  }
}

/* ---------------- 状态页签 + 计数 ---------------- */
const { planTabs, inspectionTabs, hazardTabs, loadPlanCounts, loadInspectionCounts, loadHazardCounts } =
  useSafetyCounts()

/* ---------------- 巡检计划 ---------------- */
const planSearch = ref<Record<string, unknown>>({ q: '', plan_type: '' })

const {
  items: planItems,
  total: planTotal,
  loading: planLoading,
  query: planQuery,
  load: loadPlans,
  search: searchPlans,
  reset: resetPlans,
  setStatus: setPlanStatus,
  setPage: setPlanPage,
  setSize: setPlanSize,
  onSortChange: onPlanSort,
} = useListPage<SafetyPlan>({
  fetch: async (params) => {
    const merged: ListQuery = { ...(params as ListQuery) }
    merged.q = (planSearch.value.q as string) || undefined
    merged.filters = {
      ...((merged.filters as Record<string, unknown>) || {}),
      plan_type: (planSearch.value.plan_type as string) || undefined,
    }
    const data = await listSafetyPlans(merged)
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  defaultStatus: 'all',
  onLoaded: () => void loadPlanCounts(),
})

function onPlanReset() {
  planSearch.value = { q: '', plan_type: '' }
  resetPlans()
}

/* ---------------- 巡检记录 ---------------- */
const inspectionSearch = ref<Record<string, unknown>>({ q: '', result: '' })

const {
  items: inspectionItems,
  total: inspectionTotal,
  loading: inspectionLoading,
  query: inspectionQuery,
  load: loadInspections,
  search: searchInspections,
  reset: resetInspections,
  setStatus: setInspectionStatus,
  setPage: setInspectionPage,
  setSize: setInspectionSize,
  onSortChange: onInspectionSort,
} = useListPage<SafetyInspection>({
  fetch: async (params) => {
    const merged: ListQuery = { ...(params as ListQuery) }
    merged.q = (inspectionSearch.value.q as string) || undefined
    merged.filters = {
      ...((merged.filters as Record<string, unknown>) || {}),
      result: (inspectionSearch.value.result as string) || undefined,
    }
    const data = await listSafetyInspections(merged)
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  defaultStatus: 'all',
  autoLoad: false,
  onLoaded: () => void loadInspectionCounts(),
})

function onInspectionReset() {
  inspectionSearch.value = { q: '', result: '' }
  resetInspections()
}

/* ---------------- 隐患 ---------------- */
const hazardSearch = ref<Record<string, unknown>>({ q: '', level: '' })

const {
  items: hazardItems,
  total: hazardTotal,
  loading: hazardLoading,
  query: hazardQuery,
  load: loadHazards,
  search: searchHazards,
  reset: resetHazards,
  setStatus: setHazardStatus,
  setPage: setHazardPage,
  setSize: setHazardSize,
  onSortChange: onHazardSort,
} = useListPage<SafetyHazard>({
  fetch: async (params) => {
    const merged: ListQuery = { ...(params as ListQuery) }
    merged.q = (hazardSearch.value.q as string) || undefined
    merged.filters = {
      ...((merged.filters as Record<string, unknown>) || {}),
      level: (hazardSearch.value.level as string) || undefined,
    }
    const data = await listSafetyHazards(merged)
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  defaultStatus: 'all',
  autoLoad: false,
  onLoaded: () => void loadHazardCounts(),
})

function onHazardReset() {
  hazardSearch.value = { q: '', level: '' }
  resetHazards()
}

/* ---------------- 页签懒加载 ---------------- */
const activeTab = ref('plan')
const loadedTabs = ref<Record<string, boolean>>({ plan: true, inspection: false, hazard: false })

watch(activeTab, (v) => {
  if (loadedTabs.value[v]) return
  loadedTabs.value[v] = true
  if (v === 'inspection') {
    void loadInspections()
    void loadInspectionCounts()
  } else if (v === 'hazard') {
    void loadHazards()
    void loadHazardCounts()
  }
})

onMounted(() => {
  void loadBoard()
  void loadPlanCounts()
})

/* ---------------- 计划：新增 / 编辑 ---------------- */
const planVisible = ref(false)
const planMode = ref<'create' | 'edit'>('create')
const planTarget = ref<SafetyPlan | null>(null)

function openPlanCreate() {
  planMode.value = 'create'
  planTarget.value = null
  planVisible.value = true
}

function openPlanEdit(row: SafetyPlan) {
  planMode.value = 'edit'
  planTarget.value = row
  planVisible.value = true
}

function onPlanSaved() {
  void loadPlans()
  void loadBoard()
}

async function doDeletePlan(row: SafetyPlan) {
  try {
    await deleteSafetyPlan(row.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    void loadPlans()
  } catch {
    /* http 层已提示 */
  }
}

/* ---------------- 巡检记录：登记 / 编辑 / 提交 ---------------- */
const inspectionVisible = ref(false)
const inspectionMode = ref<'create' | 'edit' | 'submit'>('create')
/** 已提交 / 已闭环的记录不可改，仅查看 */
const inspectionReadonly = ref(false)
const inspectionTarget = ref<SafetyInspection | null>(null)

function openInspectionCreate() {
  inspectionMode.value = 'create'
  inspectionReadonly.value = false
  inspectionTarget.value = null
  inspectionVisible.value = true
}

function openInspectionEdit(row: SafetyInspection) {
  inspectionMode.value = 'edit'
  inspectionReadonly.value = row.status !== 'draft'
  inspectionTarget.value = row
  inspectionVisible.value = true
}

function openInspectionSubmit(row: SafetyInspection) {
  inspectionMode.value = 'submit'
  inspectionReadonly.value = false
  inspectionTarget.value = row
  inspectionVisible.value = true
}

function onInspectionSaved() {
  void loadInspections()
  void loadBoard()
  // 巡检记录提交时异常项会自动生成隐患单（FB202612160006）：隐患列表与计数必须同步刷新，
  // 否则切回「隐患整改」页签看到的是旧数据（KPI 已计 3 条未闭环、列表仍显示旧 2 条）。
  void loadHazards()
  void loadHazardCounts()
}

async function doDeleteInspection(row: SafetyInspection) {
  try {
    await deleteSafetyInspection(row.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    void loadInspections()
  } catch {
    /* http 层已提示 */
  }
}

async function doCloseInspection(row: SafetyInspection) {
  try {
    await closeSafetyInspection(row.id)
    ElMessage.success(t('common.message.submitSuccess'))
    void loadInspections()
    void loadBoard()
  } catch {
    /* http 层已提示 */
  }
}

/* ---------------- 隐患：上报 / 整改 / 验证 ---------------- */
const hazardVisible = ref(false)

function openHazardCreate() {
  hazardVisible.value = true
}

function onHazardSaved() {
  void loadHazards()
  void loadBoard()
}

const rectifyVisible = ref(false)
const rectifyTarget = ref<SafetyHazard | null>(null)

function openRectify(row: SafetyHazard) {
  rectifyTarget.value = row
  rectifyVisible.value = true
}

const verifyVisible = ref(false)
const verifyTarget = ref<SafetyHazard | null>(null)

function openVerify(row: SafetyHazard) {
  verifyTarget.value = row
  verifyVisible.value = true
}

function onRowAction(key: string, row: Record<string, unknown>) {
  // 三个页签共用一个回调，行类型按当前页签收窄
  if (key === 'edit') {
    if (activeTab.value === 'plan') openPlanEdit(row as unknown as SafetyPlan)
    else openInspectionEdit(row as unknown as SafetyInspection)
  } else if (key === 'delete') {
    if (activeTab.value === 'plan') void doDeletePlan(row as unknown as SafetyPlan)
    else void doDeleteInspection(row as unknown as SafetyInspection)
  } else if (key === 'submit') {
    openInspectionSubmit(row as unknown as SafetyInspection)
  } else if (key === 'close') {
    void doCloseInspection(row as unknown as SafetyInspection)
  } else if (key === 'rectify') {
    openRectify(row as unknown as SafetyHazard)
  } else if (key === 'verify') {
    openVerify(row as unknown as SafetyHazard)
  }
}
</script>

<template>
  <div class="bs-page bs-page--fill safety-page">
    <PageHeader :title="t('safety.title')">
      <template #actions>
        <el-button v-permission="'safety:inspection:create'" type="primary" @click="openPlanCreate">
          {{ t('safety.plan.create') }}
        </el-button>
        <el-button v-permission="'safety:inspection:create'" @click="openInspectionCreate">
          {{ t('safety.inspection.create') }}
        </el-button>
        <el-button v-permission="'safety:hazard:create'" @click="openHazardCreate">
          {{ t('safety.hazard.create') }}
        </el-button>
      </template>
    </PageHeader>

    <div class="safety-stats">
      <div class="stat-card">
        <div class="stat-label">{{ t('safety.stats.planCount') }}</div>
        <div class="stat-value">{{ board?.planTotal ?? 0 }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">{{ t('safety.stats.monthInspections') }}</div>
        <div class="stat-value">{{ board?.monthInspections ?? 0 }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">{{ t('safety.stats.openHazards') }}</div>
        <div class="stat-value">{{ board?.openHazards ?? 0 }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">{{ t('safety.stats.overdueHazards') }}</div>
        <div class="stat-value" :class="{ 'is-danger': (board?.overdueHazards ?? 0) > 0 }">
          {{ board?.overdueHazards ?? 0 }}
        </div>
      </div>
      <div class="stat-card" :title="t('safety.stats.completionTip')">
        <div class="stat-label">{{ t('safety.stats.completion') }}</div>
        <div class="stat-value">{{ board?.completion?.rate ?? 0 }}%</div>
        <div class="stat-sub">
          {{ board?.completion?.doneCount ?? 0 }} / {{ board?.completion?.expectedCount ?? 0 }}
          {{ t('safety.stats.times') }}
        </div>
      </div>
    </div>

    <el-tabs v-model="activeTab" class="safety-tabs">
      <!-- 巡检计划 -->
      <el-tab-pane :label="t('safety.plan.tab')" name="plan">
        <PlanTab
          v-model:search="planSearch"
          :tabs="planTabs"
          :items="planItems"
          :loading="planLoading"
          :total="planTotal"
          :page="Number(planQuery.page)"
          :size="Number(planQuery.size)"
          :status="String(planQuery.status)"
          @search="searchPlans()"
          @reset="onPlanReset"
          @update:status="setPlanStatus($event)"
          @update:page="setPlanPage"
          @update:size="setPlanSize"
          @sort-change="onPlanSort"
          @edit="openPlanEdit"
          @action="onRowAction"
        />
      </el-tab-pane>

      <!-- 巡检记录 -->
      <el-tab-pane :label="t('safety.inspection.tab')" name="inspection">
        <InspectionTab
          v-model:search="inspectionSearch"
          :tabs="inspectionTabs"
          :items="inspectionItems"
          :loading="inspectionLoading"
          :total="inspectionTotal"
          :page="Number(inspectionQuery.page)"
          :size="Number(inspectionQuery.size)"
          :status="String(inspectionQuery.status)"
          @search="searchInspections()"
          @reset="onInspectionReset"
          @update:status="setInspectionStatus($event)"
          @update:page="setInspectionPage"
          @update:size="setInspectionSize"
          @sort-change="onInspectionSort"
          @edit="openInspectionEdit"
          @action="onRowAction"
        />
      </el-tab-pane>

      <!-- 隐患整改 -->
      <el-tab-pane :label="t('safety.hazard.tab')" name="hazard">
        <HazardTab
          v-model:search="hazardSearch"
          :tabs="hazardTabs"
          :items="hazardItems"
          :loading="hazardLoading"
          :total="hazardTotal"
          :page="Number(hazardQuery.page)"
          :size="Number(hazardQuery.size)"
          :status="String(hazardQuery.status)"
          @search="searchHazards()"
          @reset="onHazardReset"
          @update:status="setHazardStatus($event)"
          @update:page="setHazardPage"
          @update:size="setHazardSize"
          @sort-change="onHazardSort"
          @action="onRowAction"
        />
      </el-tab-pane>
    </el-tabs>

    <!-- 计划：新增 / 编辑 -->
    <PlanFormDialog
      v-model:visible="planVisible"
      :mode="planMode"
      :target="planTarget"
      @saved="onPlanSaved"
    />

    <!-- 巡检记录：登记 / 编辑 / 提交 -->
    <InspectionFormDialog
      v-model:visible="inspectionVisible"
      :mode="inspectionMode"
      :read-only="inspectionReadonly"
      :target="inspectionTarget"
      @saved="onInspectionSaved"
    />

    <!-- 隐患上报 -->
    <HazardFormDialog v-model:visible="hazardVisible" @saved="onHazardSaved" />

    <!-- 隐患整改 -->
    <HazardRectifyDialog
      v-model:visible="rectifyVisible"
      :target="rectifyTarget"
      @saved="onHazardSaved"
    />

    <!-- 隐患验证 -->
    <HazardVerifyDialog
      v-model:visible="verifyVisible"
      :target="verifyTarget"
      @saved="onHazardSaved"
    />
  </div>
</template>

<style scoped>
.safety-page {
  height: 100%;
  min-height: 0;
}

.safety-stats {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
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
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.stat-value {
  margin-top: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-lg);
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.stat-value.is-danger {
  color: var(--bs-color-semantic-danger);
}

.stat-sub {
  margin-top: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.safety-tabs {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.safety-tabs :deep(.el-tabs__header) {
  flex: none;
  margin-bottom: var(--bs-space-2);
}

.safety-tabs :deep(.el-tabs__content) {
  flex: 1 1 auto;
  min-height: 0;
  overflow: hidden;
}

.safety-tabs :deep(.el-tab-pane) {
  height: 100%;
  min-height: 0;
}
</style>
