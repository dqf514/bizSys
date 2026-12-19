<script setup lang="ts">
/**
 * 计量器具台账（`ast_metrology_instrument`，0.45.0）。
 *
 * - 列表 / 状态页签 / 检索 / 导出走 `useListPage` + `ListTable`（窄屏自动卡片）；
 * - 建账时可选资源（设备 / 固定资产 / 手工资源），也可只填器具名称（自动建独立标准器资源）；
 * - 行内动作：详情 / 编辑 / 归档证书 / 发起检定 / 停用 / 删除；
 * - 统计卡来自 `GET /asset/metrology/summary`。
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
import CalibDueBadge from '@/modules/asset/components/CalibDueBadge.vue'
import RowDetailDrawer from '@/components/ledger/RowDetailDrawer.vue'
import { useListPage } from '@/composables/useListPage'
import { useIsMobile } from '@/composables/useIsMobile'
import {
  getMetrologySummary,
  getResourceOptions,
  getStrongStandardOptions,
  initiateInstruments,
  instrumentApi,
  listCerts,
  type StrongStandardOption,
} from '@/api/metrology'
import type { ListColumn } from '@/components/list/types'
import type { MetrologyCertRow, MetrologyInstrumentRow, MetrologySummary } from '@/api/types'

defineOptions({ name: 'MetrologyInstrumentList' })

const NS = 'asset.metrologyInstrument'
const { t } = useI18n()
const { isMobile } = useIsMobile()

const categoryOptions = computed(() => [
  { value: 'verify', label: t(`${NS}.option.category.verify`) },
  { value: 'calibrate', label: t(`${NS}.option.category.calibrate`) },
  { value: 'check', label: t(`${NS}.option.category.check`) },
])
const traceOptions = computed(() => [
  { value: 'external', label: t(`${NS}.option.trace_type.external`) },
  { value: 'self', label: t(`${NS}.option.trace_type.self`) },
  { value: 'exempt', label: t(`${NS}.option.trace_type.exempt`) },
])

const columns: ListColumn[] = [
  { prop: 'instrumentNo', minWidth: 150, showOverflowTooltip: true, sortable: 'instrument_no' },
  { prop: 'instrumentName', minWidth: 160, showOverflowTooltip: true },
  { prop: 'resourceCode', minWidth: 150, showOverflowTooltip: true },
  { prop: 'categoryText', width: 90 },
  { prop: 'measureRange', minWidth: 120, showOverflowTooltip: true },
  { prop: 'accuracy', width: 100 },
  { prop: 'cycleMonths', width: 90 },
  { prop: 'lastDate', width: 115 },
  { prop: 'nextDate', width: 115, slot: 'nextDate' },
  { prop: 'status', width: 100, slot: 'status' },
  { prop: 'mandatory', width: 80, slot: 'mandatory' },
  { prop: 'agencyName', minWidth: 150, showOverflowTooltip: true },
  { prop: 'deptName', minWidth: 120, showOverflowTooltip: true },
  { prop: 'custodianName', width: 100 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: `${NS}.searchLabel`, placeholderKey: `${NS}.searchPlaceholder`, width: 240 },
  { key: 'category', labelKey: `${NS}.field.category`, type: 'select', options: categoryOptions.value, width: 120 },
  {
    key: 'trace_type',
    labelKey: `${NS}.field.trace_type`,
    type: 'select',
    options: traceOptions.value,
    width: 120,
  },
  {
    key: 'mandatory',
    labelKey: `${NS}.field.mandatory`,
    type: 'select',
    options: [
      { value: '1', label: t(`${NS}.option.mandatory.yes`) },
      { value: '0', label: t(`${NS}.option.mandatory.no`) },
    ],
    width: 110,
  },
])

const searchModel = ref<Record<string, unknown>>({ q: '' })

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', label: t('common.action.all'), count: 0 },
  { value: 'pending', label: t(`${NS}.status.pending`), count: 0 },
  { value: 'qualified', label: t(`${NS}.status.qualified`), count: 0 },
  { value: 'limited', label: t(`${NS}.status.limited`), count: 0 },
  { value: 'stopped', label: t(`${NS}.status.stopped`), count: 0 },
])

const list = useListPage<MetrologyInstrumentRow>({
  fetch: async (params) => {
    const data = await instrumentApi.list(params)
    void refreshCounts()
    return data
  },
  exportFn: (params) => instrumentApi.exportList(params),
  defaultStatus: 'all',
})
const { loading, items, query, pagination } = list

const summary = ref<MetrologySummary | null>(null)
const selected = ref<number[]>([])

async function refreshSummary() {
  try {
    summary.value = await getMetrologySummary()
  } catch {
    /* 统计失败不影响列表 */
  }
}

async function refreshCounts() {
  await list.loadCounts(() => instrumentApi.counts(), statusTabs.value)
}

function onSearch() {
  const filters: Record<string, unknown> = {}
  if (searchModel.value.category) filters.category = searchModel.value.category
  if (searchModel.value.trace_type) filters.trace_type = searchModel.value.trace_type
  if (searchModel.value.mandatory !== undefined && searchModel.value.mandatory !== '')
    filters.mandatory = searchModel.value.mandatory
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

function setStatus(v: string) {
  list.setStatus(v)
}

function onSelectionChange(rows: MetrologyInstrumentRow[]) {
  selected.value = rows.map((r) => r.id)
}

/* ---------------- 建账 / 编辑 ---------------- */

interface InstrumentForm {
  resourceCode: string
  instrumentNo: string
  instrumentName: string
  model: string
  spec: string
  serialNo: string
  manufacturer: string
  measureRange: string
  accuracy: string
  category: string
  mandatory: string
  strongCategory: string
  legalOrg: string
  cycleMonths: number | undefined
  cycleDays: number | undefined
  lastDate: string
  nextDate: string
  agencyName: string
  siteCode: string
  deptName: string
  custodianName: string
  applicableStandard: string
  limitParams: string
  traceType: string
  exemptReason: string
  remark: string
}

const dialog = reactive({ visible: false, mode: 'create' as 'create' | 'edit', id: 0, saving: false })
const form = reactive<InstrumentForm>({
  resourceCode: '',
  instrumentNo: '',
  instrumentName: '',
  model: '',
  spec: '',
  serialNo: '',
  manufacturer: '',
  measureRange: '',
  accuracy: '',
  category: 'calibrate',
  mandatory: '0',
  strongCategory: '',
  legalOrg: '',
  cycleMonths: 12,
  cycleDays: undefined,
  lastDate: '',
  nextDate: '',
  agencyName: '',
  siteCode: '',
  deptName: '',
  custodianName: '',
  applicableStandard: '',
  limitParams: '',
  traceType: 'external',
  exemptReason: '',
  remark: '',
})
const strongStandards = ref<StrongStandardOption[]>([])

function dueHint(state: string): string {
  if (state === 'overdue') return 'overdue'
  if (state === 'near') return 'due_soon'
  if (state === 'normal') return 'valid'
  return ''
}

async function fetchResources(q: string) {
  const data = await getResourceOptions(q)
  return (data.items ?? []).map((r) => ({ id: r.code, label: r.name || r.code, sub: r.objectType }))
}

function resetForm() {
  Object.assign(form, {
    resourceCode: '',
    instrumentNo: '',
    instrumentName: '',
    model: '',
    spec: '',
    serialNo: '',
    manufacturer: '',
    measureRange: '',
    accuracy: '',
    category: 'calibrate',
    mandatory: '0',
    strongCategory: '',
    legalOrg: '',
    cycleMonths: 12,
    cycleDays: undefined,
    lastDate: '',
    nextDate: '',
    agencyName: '',
    siteCode: '',
    deptName: '',
    custodianName: '',
    applicableStandard: '',
    limitParams: '',
    traceType: 'external',
    exemptReason: '',
    remark: '',
  })
}

async function openCreate() {
  resetForm()
  dialog.mode = 'create'
  dialog.id = 0
  dialog.visible = true
  if (!strongStandards.value.length) {
    try {
      strongStandards.value = (await getStrongStandardOptions()).items ?? []
    } catch {
      strongStandards.value = []
    }
  }
}

function openEdit(row: MetrologyInstrumentRow) {
  resetForm()
  dialog.mode = 'edit'
  dialog.id = row.id
  Object.assign(form, {
    resourceCode: row.resourceCode || '',
    instrumentName: row.instrumentName || '',
    model: row.model || '',
    spec: row.spec || '',
    serialNo: row.serialNo || '',
    manufacturer: row.manufacturer || '',
    measureRange: row.measureRange || '',
    accuracy: row.accuracy || '',
    category: row.category || 'calibrate',
    mandatory: row.mandatory ? '1' : '0',
    strongCategory: row.strongCategory || '',
    legalOrg: row.legalOrg || '',
    cycleMonths: row.cycleMonths ?? undefined,
    cycleDays: row.cycleDays ?? undefined,
    lastDate: row.lastDate || '',
    nextDate: row.nextDate || '',
    agencyName: row.agencyName || '',
    siteCode: row.siteCode || '',
    deptName: row.deptName || '',
    custodianName: row.custodianName || '',
    applicableStandard: row.applicableStandard || '',
    limitParams: row.limitParams || '',
    traceType: row.traceType || 'external',
    exemptReason: row.exemptReason || '',
    remark: row.remark || '',
  })
  dialog.visible = true
}

function applyStrongCategory(code: string) {
  const std = strongStandards.value.find((s) => s.categoryCode === code)
  if (!std) return
  if (!form.cycleMonths) form.cycleMonths = std.cycleMonths
  if (!form.legalOrg) form.legalOrg = std.legalOrg
}

async function save() {
  if (!String(form.instrumentName || '').trim()) {
    ElMessage.warning(t(`${NS}.requiredName`))
    return
  }
  if (String(form.traceType) === 'exempt' && !String(form.exemptReason || '').trim()) {
    ElMessage.warning(t(`${NS}.requiredExemptReason`))
    return
  }
  dialog.saving = true
  try {
    const payload: Record<string, unknown> = { ...form }
    if (!payload.resourceCode) delete payload.resourceCode
    if (!payload.nextDate) delete payload.nextDate
    if (dialog.mode === 'create') {
      await instrumentApi.create(payload)
    } else {
      delete payload.instrumentNo
      await instrumentApi.update(dialog.id, payload)
    }
    ElMessage.success(t('common.message.saveSuccess'))
    dialog.visible = false
    await list.refresh()
    await refreshSummary()
  } catch {
    /* http 已提示 */
  } finally {
    dialog.saving = false
  }
}

/* ---------------- 行动作 ---------------- */

/* 行详情抽屉（0.82.0 列表查看统一：首列点击 = 查看；关联区走通用端点） */
const viewVisible = ref(false)
const viewRow = ref<MetrologyInstrumentRow | null>(null)

function openView(row: MetrologyInstrumentRow) {
  viewRow.value = row
  viewVisible.value = true
}

const certDrawer = reactive({ visible: false, loading: false, rows: [] as MetrologyCertRow[], title: '' })

const initiateDialog = reactive({ visible: false, saving: false, planDate: '', ownerName: '', planType: 'calibrate' })

function rowActions(row: MetrologyInstrumentRow): ActionItem[] {
  const acts: ActionItem[] = [
    { key: 'edit', tip: 'common.action.edit', icon: 'Edit', perm: 'asset:metrologyInstrument:edit' },
    { key: 'certs', tip: `${NS}.action.certs`, icon: 'Document' },
  ]
  if (row.status === 'pending' || row.status === 'qualified' || row.status === 'limited') {
    acts.push({ key: 'stop', tip: `${NS}.action.stop`, icon: 'CircleClose', danger: true, perm: 'asset:metrologyInstrument:verify' })
  }
  if (row.status === 'stopped') {
    acts.push({ key: 'reset', tip: `${NS}.action.reset`, icon: 'RefreshLeft', perm: 'asset:metrologyInstrument:verify' })
  }
  acts.push({ key: 'delete', tip: 'common.action.delete', icon: 'Delete', danger: true, perm: 'asset:metrologyInstrument:delete' , dangerRequest: () => ({ title: pickTitle(row), remove: () => instrumentApi.remove(row.id), onDone: async () => { await list.refresh(); await refreshSummary(); }, }) })
  return acts
}

async function onRowAction(key: string, row: MetrologyInstrumentRow) {
  if (key === 'edit') return openEdit(row)
  if (key === 'certs') return openCerts(row)
  if (key === 'stop') return stopRow(row)
  if (key === 'reset') return resetRow(row)
  if (key === 'delete') return removeRow(row)
}

async function openCerts(row: MetrologyInstrumentRow) {
  certDrawer.visible = true
  certDrawer.loading = true
  certDrawer.title = `${row.instrumentNo} · ${row.instrumentName}`
  try {
    const data = await listCerts({ instrumentNo: row.instrumentNo, latestOnly: false, size: 100 })
    certDrawer.rows = data.items
  } catch {
    certDrawer.rows = []
  } finally {
    certDrawer.loading = false
  }
}

async function stopRow(row: MetrologyInstrumentRow) {
  const { value } = await ElMessageBox.prompt(t(`${NS}.stopPrompt`), t(`${NS}.action.stop`), {
    inputPlaceholder: t(`${NS}.stopPlaceholder`),
    confirmButtonText: t('common.action.confirm'),
    cancelButtonText: t('common.action.cancel'),
  })
  if (!String(value || '').trim()) return
  await instrumentApi.transition(row.id, 'stop', { stop_reason: value })
  ElMessage.success(t('common.message.saveSuccess'))
  await list.refresh()
  await refreshSummary()
}

async function resetRow(row: MetrologyInstrumentRow) {
  await instrumentApi.transition(row.id, 'reset')
  ElMessage.success(t('common.message.saveSuccess'))
  await list.refresh()
  await refreshSummary()
}

async function removeRow(row: MetrologyInstrumentRow) {
  await ElMessageBox.confirm(t(`${NS}.deleteConfirm`), t('common.action.delete'), { type: 'warning' })
  await instrumentApi.remove(row.id)
  ElMessage.success(t('common.message.deleteSuccess'))
  await list.refresh()
  await refreshSummary()
}

function openInitiate(row?: MetrologyInstrumentRow) {
  if (!row && !selected.value.length) {
    ElMessage.warning(t(`${NS}.selectFirst`))
    return
  }
  initiateDialog.planDate = ''
  initiateDialog.ownerName = ''
  initiateDialog.planType = row?.category || 'calibrate'
  initiateDialog.visible = true
  pendingInitiateIds.value = row ? [row.id] : [...selected.value]
}

const pendingInitiateIds = ref<number[]>([])

async function submitInitiate() {
  initiateDialog.saving = true
  try {
    const result = await initiateInstruments({
      ids: pendingInitiateIds.value,
      ownerName: initiateDialog.ownerName,
      planDate: initiateDialog.planDate || null,
      planType: initiateDialog.planType,
    })
    ElMessage.success(t(`${NS}.initiateDone`, { created: result.created ?? 0, skipped: result.skipped ?? 0 }))
    initiateDialog.visible = false
    selected.value = []
    await list.refresh()
    await refreshSummary()
  } catch {
    /* http 已提示 */
  } finally {
    initiateDialog.saving = false
  }
}

onMounted(() => {
  void refreshSummary()
  void refreshCounts()
})
</script>

<template>
  <ListPage :title="t(`${NS}.title`)" :loading="loading">
    <template #actions>
      <el-button v-permission="'asset:metrologyInstrument:create'" type="primary" @click="openCreate">
        {{ t(`${NS}.create`) }}
      </el-button>
      <el-button
        v-permission="'asset:metrologyInstrument:initiate'"
        :disabled="!selected.length"
        @click="openInitiate()"
      >
        {{ t(`${NS}.action.initiate`) }}
      </el-button>
      <ExportButton v-permission="'asset:metrologyInstrument:export'" :export-fn="() => list.exportList()" />
    </template>

    <template #searchBar>
      <div class="mt-stats">
        <div class="mt-stat">
          <span class="mt-stat-label">{{ t(`${NS}.stat.total`) }}</span>
          <span class="mt-stat-value">{{ summary?.total ?? '-' }}</span>
        </div>
        <div class="mt-stat">
          <span class="mt-stat-label">{{ t(`${NS}.stat.qualified`) }}</span>
          <span class="mt-stat-value ok">{{ summary?.qualified ?? '-' }}</span>
        </div>
        <div class="mt-stat">
          <span class="mt-stat-label">{{ t(`${NS}.stat.near`) }}</span>
          <span class="mt-stat-value warn">{{ summary?.near ?? '-' }}</span>
        </div>
        <div class="mt-stat">
          <span class="mt-stat-label">{{ t(`${NS}.stat.overdue`) }}</span>
          <span class="mt-stat-value danger">{{ summary?.overdue ?? '-' }}</span>
        </div>
        <div class="mt-stat">
          <span class="mt-stat-label">{{ t(`${NS}.stat.stopped`) }}</span>
          <span class="mt-stat-value">{{ summary?.stopped ?? '-' }}</span>
        </div>
      </div>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="onSearch" @reset="onReset" />
    </template>

    <template #statusTabs>
      <StatusTabs :tabs="statusTabs" :model-value="String(query.status)" @update:model-value="setStatus" />
    </template>

    <template #table>
      <ListTable
        :columns="columns"
        :data="items"
        :loading="loading"
        :total="pagination.total"
        :page="pagination.page"
        :size="pagination.size"
        selectable
        row-key="id"
        @update:page="list.setPage"
        @update:size="list.setSize"
        @selection-change="onSelectionChange"
        @sort-change="list.onSortChange"
      >
        <template #instrumentNo="{ row }">
          <el-button link type="primary" @click="openView(row)">{{ row.instrumentNo || '-' }}</el-button>
        </template>
        <template #nextDate="{ row }">
          <div class="mt-due">
            <CalibDueBadge :hint="dueHint(String(row.expireState || ''))" :ns="NS" />
            <span class="mt-due-date">{{ row.nextDate || '-' }}</span>
          </div>
        </template>
        <template #status="{ row }">
          <el-tag size="small" :type="row.status === 'stopped' ? 'danger' : row.status === 'qualified' ? 'success' : row.status === 'limited' ? 'warning' : 'info'">
            {{ t(`${NS}.status.${row.status}`) }}
          </el-tag>
        </template>
        <template #mandatory="{ row }">
          <el-tag v-if="row.mandatory" size="small" type="danger">{{ t(`${NS}.strong`) }}</el-tag>
          <span v-else>-</span>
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
    </template>
  </ListPage>

  <RowDetailDrawer
    v-model="viewVisible"
    :row="viewRow"
    :columns="columns"
    status-prefix="asset.metrologyInstrument.status"
    related-kind="ast_metrology_instrument"
  />

  <el-dialog
    v-model="dialog.visible"
    :title="dialog.mode === 'create' ? t(`${NS}.create`) : t(`${NS}.edit`)"
    width="var(--bs-layout-dialog-lg)"
    append-to-body
    destroy-on-close
  >
    <el-form :label-position="isMobile ? 'top' : 'right'" :label-width="isMobile ? undefined : '120px'">
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item :label="t(`${NS}.field.resource_code`)">
            <RemoteSelect
              v-model="form.resourceCode"
              :fetch="fetchResources"
              :disabled="dialog.mode === 'edit'"
            />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t(`${NS}.field.instrument_name`)" required>
            <el-input v-model="form.instrumentName" :maxlength="128" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.model`)">
            <el-input v-model="form.model" :maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.spec`)">
            <el-input v-model="form.spec" :maxlength="255" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.serial_no`)">
            <el-input v-model="form.serialNo" :maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.measure_range`)">
            <el-input v-model="form.measureRange" :maxlength="128" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.accuracy`)">
            <el-input v-model="form.accuracy" :maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.category`)">
            <el-select v-model="form.category" style="width: 100%">
              <el-option v-for="o in categoryOptions" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.mandatory`)">
            <el-select v-model="form.mandatory" style="width: 100%">
              <el-option :label="t(`${NS}.option.mandatory.no`)" value="0" />
              <el-option :label="t(`${NS}.option.mandatory.yes`)" value="1" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col v-if="form.mandatory === '1'" :span="8">
          <el-form-item :label="t(`${NS}.field.strong_category`)">
            <el-select v-model="form.strongCategory" clearable style="width: 100%" @change="applyStrongCategory">
              <el-option
                v-for="s in strongStandards"
                :key="s.categoryCode"
                :label="s.categoryName"
                :value="s.categoryCode"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.cycle_months`)">
            <el-input-number v-model="form.cycleMonths" :min="0" :max="120" controls-position="right" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.cycle_days`)">
            <el-input-number v-model="form.cycleDays" :min="0" :max="3650" controls-position="right" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.last_date`)">
            <el-date-picker v-model="form.lastDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.next_date`)">
            <el-date-picker v-model="form.nextDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.agency_name`)">
            <el-input v-model="form.agencyName" :maxlength="128" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.dept_name`)">
            <el-input v-model="form.deptName" :maxlength="128" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.custodian_name`)">
            <el-input v-model="form.custodianName" :maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.trace_type`)">
            <el-select v-model="form.traceType" style="width: 100%">
              <el-option v-for="o in traceOptions" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col v-if="form.traceType === 'exempt'" :span="16">
          <el-form-item :label="t(`${NS}.field.exempt_reason`)" required>
            <el-input v-model="form.exemptReason" :maxlength="300" />
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="t(`${NS}.field.limit_params`)">
            <el-input v-model="form.limitParams" :maxlength="300" :placeholder="t(`${NS}.limitPlaceholder`)" />
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="t(`${NS}.field.remark`)">
            <el-input v-model="form.remark" type="textarea" :rows="2" :maxlength="500" />
          </el-form-item>
        </el-col>
      </el-row>
    </el-form>
    <template #footer>
      <el-button @click="dialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="dialog.saving" @click="save">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="initiateDialog.visible" :title="t(`${NS}.action.initiate`)" width="var(--bs-layout-dialog-sm)" append-to-body>
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.field.plan_date`)">
        <el-date-picker v-model="initiateDialog.planDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.owner_name`)">
        <el-input v-model="initiateDialog.ownerName" :maxlength="64" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.plan_type`)">
        <el-select v-model="initiateDialog.planType" style="width: 100%">
          <el-option v-for="o in categoryOptions" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="initiateDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="initiateDialog.saving" @click="submitInitiate">
        {{ t('common.action.confirm') }}
      </el-button>
    </template>
  </el-dialog>

  <el-drawer v-model="certDrawer.visible" :title="certDrawer.title" size="var(--bs-layout-drawer-lg)">
    <div v-loading="certDrawer.loading">
      <el-empty v-if="!certDrawer.rows.length" :description="t(`${NS}.noCerts`)" />
      <el-table v-else :data="certDrawer.rows" size="small" border>
        <el-table-column prop="certNo" :label="t(`${NS}.certNo`)" min-width="160" show-overflow-tooltip />
        <el-table-column prop="version" :label="t(`${NS}.version`)" width="70">
          <template #default="{ row }">V{{ row.version }}</template>
        </el-table-column>
        <el-table-column prop="conclusionText" :label="t(`${NS}.conclusion`)" width="90" />
        <el-table-column prop="issueDate" :label="t(`${NS}.issueDate`)" width="110" />
        <el-table-column prop="validTo" :label="t(`${NS}.validTo`)" width="110" />
        <el-table-column prop="isLatest" :label="t(`${NS}.latest`)" width="80">
          <template #default="{ row }">
            <el-tag v-if="row.isLatest" size="small" type="success">{{ t(`${NS}.yes`) }}</el-tag>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </el-drawer>
</template>

<style scoped>
.mt-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 12px;
}
.mt-stat {
  min-width: 110px;
  padding: 8px 12px;
  border: 1px solid var(--bs-color-border-default);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
}
.mt-stat-label {
  display: block;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-secondary);
}
.mt-stat-value {
  font-size: var(--bs-typography-font-size-xl);
  font-weight: 600;
}
.mt-stat-value.ok {
  color: var(--bs-color-semantic-success);
}
.mt-stat-value.warn {
  color: var(--bs-color-semantic-warning);
}
.mt-stat-value.danger {
  color: var(--bs-color-semantic-danger);
}
.mt-due {
  display: flex;
  align-items: center;
  gap: 6px;
}
.mt-due-date {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-secondary);
}
</style>
