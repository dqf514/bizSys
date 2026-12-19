<script setup lang="ts">
/**
 * 检定 / 校准计划（`ast_calibration_plan`，0.45.0）。
 *
 * - 列表：指派 → 送检（机构资质校验）→ 完成（证书回写器具）；
 * - 日历：按月查看计划分布；
 * - 批量：年度生成（幂等）、计划提醒。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { pickTitle } from '@/composables/useDangerDelete'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import ListTable from '@/components/list/ListTable.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import ExportButton from '@/components/list/ExportButton.vue'
import RemoteSelect from '@/components/form/RemoteSelect.vue'
import RowDetailDrawer from '@/components/ledger/RowDetailDrawer.vue'
import { useListPage } from '@/composables/useListPage'
import {
  assignPlan,
  completePlan,
  generatePlans,
  getAgencyOptions,
  getInstrumentOptions,
  getPlanCalendar,
  planApi,
  remindPlans,
  sendPlan,
} from '@/api/metrology'
import type { ListColumn } from '@/components/list/types'
import type { MetrologyCalendar, MetrologyPlanRow } from '@/api/types'

defineOptions({ name: 'MetrologyPlanList' })

const NS = 'asset.metrologyPlan'
const { t } = useI18n()

const viewMode = ref<'list' | 'calendar'>('list')
const planTypeOptions = computed(() => [
  { value: 'verify', label: t(`${NS}.option.plan_type.verify`) },
  { value: 'calibrate', label: t(`${NS}.option.plan_type.calibrate`) },
  { value: 'check', label: t(`${NS}.option.plan_type.check`) },
])

/* 行详情抽屉（0.82.0 列表查看统一：首列点击 = 查看；关联区走通用端点） */
const viewVisible = ref(false)
const viewRow = ref<MetrologyPlanRow | null>(null)

function openView(row: MetrologyPlanRow) {
  viewRow.value = row
  viewVisible.value = true
}

const columns: ListColumn[] = [
  { prop: 'planNo', minWidth: 150, showOverflowTooltip: true, sortable: 'plan_no' },
  { prop: 'instrumentNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'instrumentName', minWidth: 160, showOverflowTooltip: true },
  { prop: 'planTypeText', width: 90 },
  { prop: 'planDate', width: 115, slot: 'planDate', sortable: 'plan_date' },
  { prop: 'ownerName', width: 110 },
  { prop: 'source', width: 90, slot: 'source' },
  { prop: 'status', width: 100, slot: 'status' },
  { prop: 'certNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'agencyName', minWidth: 150, showOverflowTooltip: true },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: `${NS}.searchLabel`, placeholderKey: `${NS}.searchPlaceholder`, width: 240 },
  {
    key: 'plan_type',
    labelKey: `${NS}.field.plan_type`,
    type: 'select',
    options: planTypeOptions.value,
    width: 130,
  },
])

const searchModel = ref<Record<string, unknown>>({ q: '' })

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', label: t('common.action.all'), count: 0 },
  { value: 'pending', label: t(`${NS}.status.pending`), count: 0 },
  { value: 'arranged', label: t(`${NS}.status.arranged`), count: 0 },
  { value: 'done', label: t(`${NS}.status.done`), count: 0 },
  { value: 'overdue', label: t(`${NS}.status.overdue`), count: 0 },
])

const list = useListPage<MetrologyPlanRow>({
  fetch: async (params) => {
    const data = await planApi.list(params)
    void refreshCounts()
    return data
  },
  exportFn: (params) => planApi.exportList(params),
  defaultStatus: 'all',
})
const { loading, items, query, pagination } = list

async function refreshCounts() {
  await list.loadCounts(() => planApi.counts(), statusTabs.value)
}

function onSearch() {
  const filters: Record<string, unknown> = {}
  if (searchModel.value.plan_type) filters.plan_type = searchModel.value.plan_type
  list.query.q = String(searchModel.value.q || '')
  list.query.filters = filters
  void list.search()
}

function onReset() {
  searchModel.value = { q: '' }
  list.query.filters = {}
  list.query.q = ''
  void list.reset()
}

/* ---------------- 新建计划 ---------------- */

interface PlanCreateForm {
  instrumentNo: string
  planDate: string
  planType: string
  ownerName: string
  remindDays: number
  remark: string
}

const createDialog = reactive({ visible: false, saving: false })
const createForm = reactive<PlanCreateForm>({
  instrumentNo: '',
  planDate: '',
  planType: 'calibrate',
  ownerName: '',
  remindDays: 30,
  remark: '',
})

function fetchInstruments(q: string) {
  return getInstrumentOptions(q).then((data) =>
    (data.items ?? []).map((i) => ({ id: i.code, label: `${i.code} · ${i.name}`, sub: i.statusText })),
  )
}

function openCreate() {
  Object.assign(createForm, {
    instrumentNo: '',
    planDate: '',
    planType: 'calibrate',
    ownerName: '',
    remindDays: 30,
    remark: '',
  })
  createDialog.visible = true
}

async function saveCreate() {
  if (!createForm.instrumentNo || !createForm.planDate) {
    ElMessage.warning(t(`${NS}.required`))
    return
  }
  createDialog.saving = true
  try {
    await planApi.create({ ...createForm })
    ElMessage.success(t('common.message.saveSuccess'))
    createDialog.visible = false
    await list.refresh()
    await refreshCounts()
  } catch {
    /* http 已提示 */
  } finally {
    createDialog.saving = false
  }
}

/* ---------------- 指派 / 送检 / 完成 ---------------- */

const assignDialog = reactive({ visible: false, saving: false, id: 0, ownerName: '' })
const sendDialog = reactive({ visible: false, saving: false, id: 0, agencyCode: '', sentDate: '', expectBackAt: '' })
const completeDialog = reactive({
  visible: false,
  saving: false,
  id: 0,
  instrumentNo: '',
  doneDate: '',
  certNo: '',
  conclusion: 'qualified',
  issueDate: '',
  validTo: '',
})

function fetchAgencies(q: string) {
  return getAgencyOptions(q).then((data) =>
    (data.items ?? []).map((a) => ({
      id: a.code,
      label: a.name,
      sub: a.usable ? a.qualValidTo || '' : t(`${NS}.agencyUnusable`),
    })),
  )
}

function openAssign(row: MetrologyPlanRow) {
  assignDialog.id = row.id
  assignDialog.ownerName = row.ownerName || ''
  assignDialog.visible = true
}

async function submitAssign() {
  assignDialog.saving = true
  try {
    await assignPlan(assignDialog.id, { ownerName: assignDialog.ownerName })
    ElMessage.success(t('common.message.saveSuccess'))
    assignDialog.visible = false
    await list.refresh()
  } catch {
    /* http 已提示 */
  } finally {
    assignDialog.saving = false
  }
}

function openSend(row: MetrologyPlanRow) {
  sendDialog.id = row.id
  sendDialog.agencyCode = ''
  sendDialog.sentDate = ''
  sendDialog.expectBackAt = ''
  sendDialog.visible = true
}

async function submitSend() {
  if (!sendDialog.agencyCode) {
    ElMessage.warning(t(`${NS}.requiredAgency`))
    return
  }
  sendDialog.saving = true
  try {
    await sendPlan(sendDialog.id, {
      agencyCode: sendDialog.agencyCode,
      sentDate: sendDialog.sentDate || null,
      expectBackAt: sendDialog.expectBackAt || null,
    })
    ElMessage.success(t('common.message.saveSuccess'))
    sendDialog.visible = false
    await list.refresh()
  } catch {
    /* http 已提示 */
  } finally {
    sendDialog.saving = false
  }
}

function openComplete(row: MetrologyPlanRow) {
  completeDialog.id = row.id
  completeDialog.instrumentNo = row.instrumentNo
  completeDialog.doneDate = ''
  completeDialog.certNo = row.certNo || ''
  completeDialog.conclusion = 'qualified'
  completeDialog.issueDate = ''
  completeDialog.validTo = ''
  completeDialog.visible = true
}

async function submitComplete() {
  if (!completeDialog.certNo) {
    ElMessage.warning(t(`${NS}.requiredCert`))
    return
  }
  completeDialog.saving = true
  try {
    await completePlan(completeDialog.id, {
      doneDate: completeDialog.doneDate || null,
      certNo: completeDialog.certNo,
      certData: {
        instrumentNo: completeDialog.instrumentNo,
        certNo: completeDialog.certNo,
        conclusion: completeDialog.conclusion,
        issueDate: completeDialog.issueDate || completeDialog.doneDate || new Date().toISOString().slice(0, 10),
        validTo: completeDialog.validTo || null,
      },
    })
    ElMessage.success(t('common.message.saveSuccess'))
    completeDialog.visible = false
    await list.refresh()
    await refreshCounts()
  } catch {
    /* http 已提示 */
  } finally {
    completeDialog.saving = false
  }
}

/* ---------------- 年度生成 / 提醒 ---------------- */

const generateDialog = reactive({ visible: false, saving: false, year: new Date().getFullYear(), includeOverdue: false })

async function submitGenerate() {
  generateDialog.saving = true
  try {
    const result = await generatePlans({ year: generateDialog.year, includeOverdue: generateDialog.includeOverdue })
    ElMessage.success(t(`${NS}.generateDone`, { created: result.created ?? 0, skipped: result.skipped ?? 0 }))
    generateDialog.visible = false
    await list.refresh()
    await refreshCounts()
    if (viewMode.value === 'calendar') await loadCalendar()
  } catch {
    /* http 已提示 */
  } finally {
    generateDialog.saving = false
  }
}

async function doRemind() {
  const result = await remindPlans([])
  ElMessage.success(t(`${NS}.remindDone`, { messages: result.messages ?? 0, skipped: result.skipped ?? 0 }))
}

/* ---------------- 日历 ---------------- */

const calendar = ref<MetrologyCalendar | null>(null)
const calendarLoading = ref(false)
const calYear = ref(new Date().getFullYear())
const calMonth = ref(new Date().getMonth() + 1)

async function loadCalendar() {
  calendarLoading.value = true
  try {
    calendar.value = await getPlanCalendar(calYear.value, calMonth.value)
  } catch {
    calendar.value = null
  } finally {
    calendarLoading.value = false
  }
}

function shiftMonth(delta: number) {
  let m = calMonth.value + delta
  let y = calYear.value
  if (m < 1) {
    m = 12
    y -= 1
  } else if (m > 12) {
    m = 1
    y += 1
  }
  calMonth.value = m
  calYear.value = y
  void loadCalendar()
}

function setView(mode: 'list' | 'calendar') {
  viewMode.value = mode
  if (mode === 'calendar') void loadCalendar()
}

const calendarCells = computed(() => {
  if (!calendar.value) return []
  const firstWeekday = calendar.value.firstWeekday
  const days = calendar.value.daysInMonth
  const cells: Array<{ day: number | null; items: Array<Record<string, unknown>> }> = []
  for (let i = 0; i < firstWeekday; i += 1) cells.push({ day: null, items: [] })
  for (let d = 1; d <= days; d += 1) {
    cells.push({ day: d, items: calendar.value.byDay[String(d)] ?? [] })
  }
  return cells
})

/* ---------------- 行动作 ---------------- */

function rowActions(row: MetrologyPlanRow): ActionItem[] {
  const acts: ActionItem[] = []
  if (row.status === 'pending' || row.status === 'overdue') {
    acts.push({ key: 'assign', tip: `${NS}.action.assign`, icon: 'Edit', perm: 'asset:metrologyPlan:assign' })
  }
  if (row.status !== 'done') {
    acts.push({ key: 'send', tip: `${NS}.action.send`, icon: 'Promotion', perm: 'asset:metrologyPlan:assign' })
    acts.push({ key: 'complete', tip: `${NS}.action.complete`, icon: 'CircleCheck', perm: 'asset:metrologyPlan:complete' })
  }
  if (row.status !== 'done') {
    acts.push({ key: 'delete', tip: 'common.action.delete', icon: 'Delete', danger: true, perm: 'asset:metrologyPlan:delete' , dangerRequest: () => ({ title: pickTitle(row), remove: () => planApi.remove(row.id), onDone: async () => { await list.refresh(); await refreshCounts(); }, }) })
  }
  return acts
}

async function onRowAction(key: string, row: MetrologyPlanRow) {
  if (key === 'assign') return openAssign(row)
  if (key === 'send') return openSend(row)
  if (key === 'complete') return openComplete(row)
  if (key === 'delete') {
    await ElMessageBox.confirm(t(`${NS}.deleteConfirm`), t('common.action.delete'), { type: 'warning' })
    await planApi.remove(row.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    await list.refresh()
    await refreshCounts()
  }
}

onMounted(() => {
  void refreshCounts()
})
</script>

<template>
  <ListPage :title="t(`${NS}.title`)" :loading="loading">
    <template #actions>
      <el-segmented
        :model-value="viewMode"
        :options="[
          { label: t(`${NS}.viewList`), value: 'list' },
          { label: t(`${NS}.viewCalendar`), value: 'calendar' },
        ]"
        @update:model-value="(v: string | number | boolean) => setView(v as 'list' | 'calendar')"
      />
      <el-button v-permission="'asset:metrologyPlan:create'" type="primary" @click="openCreate">
        {{ t(`${NS}.create`) }}
      </el-button>
      <el-button v-permission="'asset:metrologyPlan:generate'" @click="generateDialog.visible = true">
        {{ t(`${NS}.action.generate`) }}
      </el-button>
      <el-button v-permission="'asset:metrologyPlan:remind'" @click="doRemind">
        {{ t(`${NS}.action.remind`) }}
      </el-button>
      <ExportButton v-permission="'asset:metrologyPlan:export'" :export-fn="() => list.exportList()" />
    </template>

    <template v-if="viewMode === 'list'" #searchBar>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="onSearch" @reset="onReset" />
    </template>
    <template v-if="viewMode === 'list'" #statusTabs>
      <StatusTabs :tabs="statusTabs" :model-value="String(query.status)" @update:model-value="list.setStatus" />
    </template>

    <template #table>
      <ListTable
        v-if="viewMode === 'list'"
        :columns="columns"
        :data="items"
        :loading="loading"
        :total="pagination.total"
        :page="pagination.page"
        :size="pagination.size"
        row-key="id"
        @update:page="list.setPage"
        @update:size="list.setSize"
        @sort-change="list.onSortChange"
      >
        <template #planDate="{ row }">
          <span :class="{ 'mt-overdue': row.overdue }">{{ row.planDate || '-' }}</span>
        </template>
        <template #source="{ row }">
          {{ row.source === 'auto' ? t(`${NS}.option.source.auto`) : t(`${NS}.option.source.manual`) }}
        </template>
        <template #status="{ row }">
          <el-tag size="small" :type="row.status === 'overdue' ? 'danger' : row.status === 'done' ? 'success' : row.status === 'arranged' ? 'warning' : 'info'">
            {{ t(`${NS}.status.${row.status}`) }}
          </el-tag>
        </template>
        <template #planNo="{ row }">
          <el-button link type="primary" @click="openView(row)">{{ row.planNo || '-' }}</el-button>
        </template>
        <template #extraColumns>
          <el-table-column :label="t('common.action.operate')" width="130" fixed="right">
            <template #default="{ row }">
              <ActionBar :actions="rowActions(row)" @select="(k: string) => onRowAction(k, row)" />
            </template>
          </el-table-column>
        </template>
        <template #cardFooter="{ row }">
          <ActionBar :actions="rowActions(row)" @select="(k: string) => onRowAction(k, row)" />
        </template>
      </ListTable>

      <div v-else class="mt-calendar" v-loading="calendarLoading">
        <div class="mt-calendar-head">
          <el-button size="small" @click="shiftMonth(-1)">{{ t(`${NS}.prevMonth`) }}</el-button>
          <strong>{{ calYear }}-{{ String(calMonth).padStart(2, '0') }}</strong>
          <el-button size="small" @click="shiftMonth(1)">{{ t(`${NS}.nextMonth`) }}</el-button>
          <span v-if="calendar" class="mt-calendar-summary">
            {{ t(`${NS}.calendarSummary`, calendar.summary) }}
          </span>
        </div>
        <div class="mt-calendar-grid">
          <div v-for="w in 7" :key="`w${w}`" class="mt-calendar-week">
            {{ t(`${NS}.week.${w - 1}`) }}
          </div>
          <div v-for="(cell, idx) in calendarCells" :key="idx" class="mt-calendar-cell" :class="{ empty: !cell.day }">
            <span v-if="cell.day" class="mt-calendar-day">{{ cell.day }}</span>
            <div v-for="item in cell.items.slice(0, 4)" :key="String(item.id)" class="mt-calendar-item">
              {{ item.instrumentNo }} · {{ item.instrumentName }}
            </div>
          </div>
        </div>
      </div>
    </template>
  </ListPage>

  <RowDetailDrawer
    v-model="viewVisible"
    :row="viewRow"
    :columns="columns"
    status-prefix="asset.metrologyPlan.status"
    related-kind="ast_calibration_plan"
  />

  <el-dialog v-model="createDialog.visible" :title="t(`${NS}.create`)" width="var(--bs-layout-dialog-sm)" append-to-body>
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.field.instrument_no`)" required>
        <RemoteSelect v-model="createForm.instrumentNo" :fetch="fetchInstruments" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.plan_date`)" required>
        <el-date-picker v-model="createForm.planDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.plan_type`)">
        <el-select v-model="createForm.planType" style="width: 100%">
          <el-option v-for="o in planTypeOptions" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.owner_name`)">
        <el-input v-model="createForm.ownerName" :maxlength="64" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.remark`)">
        <el-input v-model="createForm.remark" type="textarea" :rows="2" :maxlength="500" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="createDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="createDialog.saving" @click="saveCreate">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="assignDialog.visible" :title="t(`${NS}.action.assign`)" width="var(--bs-layout-dialog-xs)" append-to-body>
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.field.owner_name`)">
        <el-input v-model="assignDialog.ownerName" :maxlength="64" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="assignDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="assignDialog.saving" @click="submitAssign">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="sendDialog.visible" :title="t(`${NS}.action.send`)" width="var(--bs-layout-dialog-sm)" append-to-body>
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.field.agency_name`)" required>
        <RemoteSelect v-model="sendDialog.agencyCode" :fetch="fetchAgencies" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.sent_date`)">
        <el-date-picker v-model="sendDialog.sentDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.expect_back_at`)">
        <el-date-picker v-model="sendDialog.expectBackAt" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="sendDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="sendDialog.saving" @click="submitSend">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="completeDialog.visible" :title="t(`${NS}.action.complete`)" width="var(--bs-layout-dialog-sm)" append-to-body>
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.field.done_date`)">
        <el-date-picker v-model="completeDialog.doneDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.cert_no`)" required>
        <el-input v-model="completeDialog.certNo" :maxlength="64" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.conclusion`)">
        <el-select v-model="completeDialog.conclusion" style="width: 100%">
          <el-option :label="t(`${NS}.option.conclusion.qualified`)" value="qualified" />
          <el-option :label="t(`${NS}.option.conclusion.limited`)" value="limited" />
          <el-option :label="t(`${NS}.option.conclusion.unqualified`)" value="unqualified" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.issue_date`)">
        <el-date-picker v-model="completeDialog.issueDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.valid_to`)">
        <el-date-picker v-model="completeDialog.validTo" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="completeDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="completeDialog.saving" @click="submitComplete">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="generateDialog.visible" :title="t(`${NS}.action.generate`)" width="var(--bs-layout-dialog-xs)" append-to-body>
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.field.year`)">
        <el-input-number v-model="generateDialog.year" :min="2000" :max="2100" controls-position="right" style="width: 100%" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.include_overdue`)">
        <el-switch v-model="generateDialog.includeOverdue" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="generateDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="generateDialog.saving" @click="submitGenerate">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.mt-overdue {
  color: var(--bs-color-semantic-danger);
  font-weight: 600;
}
.mt-calendar {
  height: 100%;
  overflow: auto;
}
.mt-calendar-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
}
.mt-calendar-summary {
  margin-left: auto;
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-xs);
}
.mt-calendar-grid {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: 6px;
}
.mt-calendar-week {
  text-align: center;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-secondary);
  padding: 4px 0;
}
.mt-calendar-cell {
  min-height: 86px;
  border: 1px solid var(--bs-color-border-default);
  border-radius: var(--bs-radius-md);
  padding: 4px 6px;
  background: var(--bs-color-bg-surface);
  font-size: var(--bs-typography-font-size-xs);
  overflow: hidden;
}
.mt-calendar-cell.empty {
  background: transparent;
  border-style: dashed;
}
.mt-calendar-day {
  font-weight: 600;
}
.mt-calendar-item {
  margin-top: 2px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--bs-color-fg-secondary);
}
</style>
