<script setup lang="ts">
/**
 * 资源总控（0.47.0）：一物一档 + 17 位统一码 + 跨域资源同步。
 *
 * 这里只做**索引与分类**：专业属性仍回到设备 / 固定资产 / 物料 / 工具 / 工装 / 软件 / 危化品 / 样件各自页面维护。
 */
import { onMounted, onUnmounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import ListPage from '@/components/list/ListPage.vue'
import ListTable from '@/components/list/ListTable.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import { useListPage } from '@/composables/useListPage'
import { useIsMobile } from '@/composables/useIsMobile'
import {
  backfillResourceCodes,
  generateResourceCode,
  getResource,
  getResourceCounts,
  getResourceLabelQrBlob,
  listResourceCategories,
  listResources,
  resolveResourceAlias,
  syncResources,
  updateResource,
} from '@/api/resource'
import type { ListColumn } from '@/components/list/types'
import type {
  ResourceCategoryRow,
  ResourceEventRow,
  ResourceInstrumentRow,
  ResourceRow,
} from '@/api/types'

defineOptions({ name: 'ResourceConsole' })

const NS = 'asset.resource'
const { t, te } = useI18n()
const { isMobile } = useIsMobile()
const router = useRouter()

const columns: ListColumn[] = [
  { prop: 'code', labelKey: `${NS}.field.code`, minWidth: 190, slot: 'code' },
  { prop: 'legacyCode', labelKey: `${NS}.field.legacy_code`, minWidth: 150, showOverflowTooltip: true },
  { prop: 'name', labelKey: `${NS}.field.name`, minWidth: 180, showOverflowTooltip: true },
  { prop: 'objectType', labelKey: `${NS}.field.object_type`, width: 110, slot: 'objectType' },
  { prop: 'categoryName', labelKey: `${NS}.field.category`, minWidth: 150, showOverflowTooltip: true },
  { prop: 'deptName', labelKey: `${NS}.field.dept_name`, minWidth: 130, showOverflowTooltip: true },
  { prop: 'status', labelKey: `${NS}.field.status`, width: 100, slot: 'status' },
  { prop: 'metrologyStatus', labelKey: `${NS}.field.metrology`, width: 110, slot: 'metrology' },
  { prop: 'nextCalibrationDate', labelKey: `${NS}.field.next_date`, width: 120 },
  { prop: 'instruments', labelKey: `${NS}.field.instrument_count`, width: 90 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160 },
]

const objectTypeOptions = [
  'equipment',
  'fixed_asset',
  'material',
  'tool',
  'fixture',
  'software',
  'chemical',
  'sample',
  'other',
]

const searchFields: SearchField[] = [
  { key: 'q', labelKey: `${NS}.searchLabel`, placeholderKey: `${NS}.searchPlaceholder`, width: 260 },
  {
    key: 'object_type',
    labelKey: `${NS}.field.object_type`,
    type: 'select',
    options: objectTypeOptions.map((v) => ({ value: v, label: t(`${NS}.type.${v}`) })),
    width: 150,
  },
]

const searchModel = ref<Record<string, unknown>>({ q: '' })
const STATUS_ORDER = ['in_use', 'idle', 'repairing', 'to_repair', 'sealed', 'scrapped']

function buildTabs(byStatus: Record<string, number> = {}, all = 0): StatusTabItem[] {
  const extra = Object.keys(byStatus)
    .filter((k) => k && k !== 'all' && !STATUS_ORDER.includes(k) && Number(byStatus[k] || 0) > 0)
    .sort()
  const values = [...STATUS_ORDER, ...extra]
  return [
    { value: 'all', label: t('common.action.all'), count: all },
    ...values.map((v) => ({
      value: v,
      label: te(`${NS}.status.${v}`) ? t(`${NS}.status.${v}`) : v,
      count: Number(byStatus[v] || 0),
    })),
  ]
}

const statusTabs = ref<StatusTabItem[]>(buildTabs())

const list = useListPage<ResourceRow>({
  fetch: async (params) => {
    const data = await listResources(params)
    void refreshCounts()
    return data
  },
  defaultStatus: 'all',
})
const { loading, items, query, pagination } = list

async function refreshCounts() {
  try {
    const counts = await getResourceCounts()
    statusTabs.value = buildTabs(counts.byStatus || {}, Number(counts.all || 0))
  } catch {
    /* 统计失败不影响列表 */
  }
}

function onSearch() {
  const filters: Record<string, unknown> = {}
  if (searchModel.value.object_type) filters.object_type = searchModel.value.object_type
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

/* ---------------- 详情 ---------------- */

const drawer = reactive({
  visible: false,
  loading: false,
  row: null as ResourceRow | null,
  events: [] as ResourceEventRow[],
  instruments: [] as ResourceInstrumentRow[],
})

async function openDetail(row: ResourceRow) {
  drawer.visible = true
  drawer.loading = true
  try {
    const data = await getResource(row.id)
    drawer.row = data
    drawer.events = data.eventItems ?? []
    drawer.instruments = data.instrumentItems ?? []
  } catch {
    drawer.row = null
  } finally {
    drawer.loading = false
  }
}

/* ---------------- 编辑 / 生成码 ---------------- */

const editDialog = reactive({ visible: false, saving: false, id: 0 })
const editForm = reactive<Record<string, unknown>>({
  name: '',
  categoryCode: '',
  categoryName: '',
  subCategoryCode: '',
  subCategoryName: '',
  gateCode: '',
  gateName: '',
  companyCode: '',
  location: '',
  custodianName: '',
  status: 'in_use',
  remark: '',
})

function openEdit(row: ResourceRow) {
  editDialog.id = row.id
  Object.assign(editForm, {
    name: row.name,
    categoryCode: row.categoryCode,
    categoryName: row.categoryName,
    subCategoryCode: row.subCategoryCode,
    subCategoryName: row.subCategoryName,
    gateCode: row.gateCode,
    gateName: row.gateName,
    companyCode: row.companyCode,
    location: row.location,
    custodianName: row.custodianName,
    status: row.status,
    remark: row.remark,
  })
  editDialog.visible = true
}

async function saveEdit() {
  editDialog.saving = true
  try {
    await updateResource(editDialog.id, { ...editForm })
    ElMessage.success(t('common.message.saveSuccess'))
    editDialog.visible = false
    await list.refresh()
  } catch {
    /* http 已提示 */
  } finally {
    editDialog.saving = false
  }
}

async function doGenerate(row: ResourceRow) {
  const code = await generateResourceCode(row.id, true)
  ElMessage.success(t(`${NS}.codeDone`, { code: code.code }))
  await list.refresh()
}

async function doSync() {
  const result = await syncResources()
  ElMessage.success(t(`${NS}.syncDone`, result))
  await list.refresh()
  await refreshCounts()
}

async function doBackfill() {
  const result = await backfillResourceCodes()
  ElMessage.success(t(`${NS}.backfillDone`, result))
  await list.refresh()
}

async function doAliasLookup() {
  const { value } = await ElMessageBox.prompt(t(`${NS}.aliasPrompt`), t(`${NS}.aliasTitle`), {
    inputPlaceholder: t(`${NS}.aliasPlaceholder`),
    confirmButtonText: t('common.action.search'),
    cancelButtonText: t('common.action.cancel'),
  })
  if (!value) return
  const hit = await resolveResourceAlias(value)
  if (!hit) {
    ElMessage.warning(t(`${NS}.aliasMiss`))
    return
  }
  ElMessage.success(t(`${NS}.aliasHit`, hit))
}

/* ---------------- 分类树 ---------------- */

const catDrawer = reactive({ visible: false, loading: false, rows: [] as ResourceCategoryRow[], q: '' })

async function openCategories() {
  catDrawer.visible = true
  catDrawer.loading = true
  try {
    catDrawer.rows = (await listResourceCategories(catDrawer.q, 300)).items ?? []
  } catch {
    catDrawer.rows = []
  } finally {
    catDrawer.loading = false
  }
}

function rowActions(_row: ResourceRow): ActionItem[] {
  return [
    { key: 'detail', tip: 'common.action.view', icon: 'View' },
    { key: 'edit', tip: 'common.action.edit', icon: 'Edit', perm: 'asset:resource:edit' },
    { key: 'code', tip: `${NS}.action.generateCode`, icon: 'Key', perm: 'asset:resource:edit' },
    { key: 'qr', tip: `${NS}.action.label`, icon: 'Postcard', perm: 'asset:resource:list' },
  ]
}

async function onRowAction(key: string, row: ResourceRow) {
  if (key === 'detail') return openDetail(row)
  if (key === 'edit') return openEdit(row)
  if (key === 'code') return doGenerate(row)
  if (key === 'qr') return openLabel(row)
}

/* ---------------- 标签二维码 / 扫码查询（0.48.0） ---------------- */

const labelDialog = reactive({ visible: false, loading: false, url: '', code: '', name: '' })

function revokeLabelUrl() {
  if (labelDialog.url) {
    URL.revokeObjectURL(labelDialog.url)
    labelDialog.url = ''
  }
}

async function openLabel(row: ResourceRow) {
  revokeLabelUrl()
  labelDialog.code = row.code || row.legacyCode || ''
  labelDialog.name = row.name || ''
  labelDialog.visible = true
  labelDialog.loading = true
  try {
    // 二维码是 SVG（不过响应信封），必须 blob + objectURL —— `<img src>` 不带 Authorization 头
    const blob = await getResourceLabelQrBlob(row.id)
    labelDialog.url = URL.createObjectURL(blob)
  } catch {
    labelDialog.url = ''
  } finally {
    labelDialog.loading = false
  }
}

function downloadLabel() {
  if (!labelDialog.url) return
  const a = document.createElement('a')
  a.href = labelDialog.url
  a.download = `${labelDialog.code || 'label'}.svg`
  a.click()
}

onMounted(() => {
  void refreshCounts()
})

onUnmounted(() => {
  revokeLabelUrl()
})
</script>

<template>
  <ListPage :title="t(`${NS}.title`)" :loading="loading">
    <template #actions>
      <el-button v-permission="'asset:resource:edit'" @click="doSync">{{ t(`${NS}.action.sync`) }}</el-button>
      <el-button v-permission="'asset:resource:edit'" @click="doBackfill">{{ t(`${NS}.action.backfill`) }}</el-button>
      <el-button v-permission="'asset:resource:list'" @click="doAliasLookup">{{ t(`${NS}.action.alias`) }}</el-button>
      <el-button v-permission="'asset:resource:list'" @click="openCategories">{{ t(`${NS}.action.categories`) }}</el-button>
      <el-button v-permission="'asset:resource:list'" @click="router.push('/asset/scan')">
        {{ t(`${NS}.action.scan`) }}
      </el-button>
    </template>

    <template #searchBar>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="onSearch" @reset="onReset" />
    </template>

    <template #statusTabs>
      <StatusTabs :tabs="statusTabs" :model-value="String(query.status)" @update:model-value="list.setStatus" />
    </template>

    <template #table>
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
        <template #code="{ row }">
          <el-button link type="primary" @click="openDetail(row)">{{ row.code || '-' }}</el-button>
        </template>
        <template #objectType="{ row }">{{ t(`${NS}.type.${row.objectType || 'other'}`) }}</template>
        <template #status="{ row }">
          <el-tag size="small" :type="row.status === 'scrapped' ? 'danger' : row.status === 'in_use' ? 'success' : 'info'">
            {{ t(`${NS}.status.${row.status || 'idle'}`) }}
          </el-tag>
        </template>
        <template #metrology="{ row }">
          <el-tag v-if="row.metrologyStatus" size="small" :type="row.metrologyStatus === 'stopped' ? 'danger' : row.metrologyStatus === 'qualified' ? 'success' : 'warning'">
            {{ t(`${NS}.metrology.${row.metrologyStatus}`) }}
          </el-tag>
          <span v-else>-</span>
        </template>
        <template #extraColumns>
          <el-table-column :label="t('common.action.operate')" width="110" fixed="right">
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

  <el-drawer v-model="drawer.visible" :title="drawer.row?.name || t(`${NS}.detail`)" size="var(--bs-layout-drawer-lg)">
    <div v-loading="drawer.loading">
      <el-descriptions v-if="drawer.row" :column="1" border size="small">
        <el-descriptions-item :label="t(`${NS}.field.code`)">{{ drawer.row.code || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.legacy_code`)">{{ drawer.row.legacyCode || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.object_type`)">{{ t(`${NS}.type.${drawer.row.objectType}`) }}</el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.category`)">{{ drawer.row.categoryName || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.dept_name`)">{{ drawer.row.deptName || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.location`)">{{ drawer.row.location || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.custodian`)">{{ drawer.row.custodianName || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.status`)">{{ t(`${NS}.status.${drawer.row.status}`) }}</el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.metrology`)">
          {{ drawer.row.metrologyStatus ? t(`${NS}.metrology.${drawer.row.metrologyStatus}`) : '-' }} /
          {{ drawer.row.nextCalibrationDate || '-' }}
        </el-descriptions-item>
      </el-descriptions>

      <div class="res-section-title">{{ t(`${NS}.instruments`) }}</div>
      <el-table :data="drawer.instruments" size="small" border>
        <el-table-column prop="instrumentNo" :label="t(`${NS}.field.instrument_no`)" min-width="150" />
        <el-table-column prop="instrumentName" :label="t(`${NS}.field.instrument_name`)" min-width="160" />
        <el-table-column :label="t(`${NS}.field.instrument_status`)" width="100">
          <template #default="{ row }">{{ row.status ? t(`${NS}.metrology.${row.status}`) : '-' }}</template>
        </el-table-column>
        <el-table-column prop="nextDate" :label="t(`${NS}.field.next_date`)" width="120" />
      </el-table>

      <div class="res-section-title">{{ t(`${NS}.events`) }}</div>
      <el-timeline>
        <el-timeline-item v-for="e in drawer.events" :key="e.id" :timestamp="e.createTime" placement="top">
          <div>{{ e.summary }}</div>
          <div class="res-event-sub">{{ e.operatorName }} · {{ e.refNo || e.refType }}</div>
        </el-timeline-item>
      </el-timeline>
    </div>
  </el-drawer>

  <el-dialog v-model="editDialog.visible" :title="t(`${NS}.edit`)" width="var(--bs-layout-dialog-md)" append-to-body>
    <el-form :label-position="isMobile ? 'top' : 'right'" :label-width="isMobile ? undefined : '120px'">
      <el-form-item :label="t(`${NS}.field.name`)"><el-input v-model="editForm.name" :maxlength="128" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.category`)"><el-input v-model="editForm.categoryName" :maxlength="64" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.sub_category`)"><el-input v-model="editForm.subCategoryName" :maxlength="64" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.location`)"><el-input v-model="editForm.location" :maxlength="128" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.custodian`)"><el-input v-model="editForm.custodianName" :maxlength="64" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.status`)">
        <el-select v-model="editForm.status" style="width: 100%">
          <el-option v-for="s in STATUS_ORDER" :key="s" :label="t(`${NS}.status.${s}`)" :value="s" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.remark`)"><el-input v-model="editForm.remark" type="textarea" :rows="2" :maxlength="500" /></el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="editDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="editDialog.saving" @click="saveEdit">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="labelDialog.visible" :title="t(`${NS}.labelTitle`)" width="var(--bs-layout-dialog-sm)" append-to-body>
    <div v-loading="labelDialog.loading" class="label-body">
      <img v-if="labelDialog.url" :src="labelDialog.url" :alt="labelDialog.code" class="label-qr" />
      <el-empty v-else :description="t(`${NS}.labelEmpty`)" :image-size="60" />
      <div class="label-code">{{ labelDialog.code }}</div>
      <div class="label-name">{{ labelDialog.name }}</div>
    </div>
    <template #footer>
      <el-button @click="labelDialog.visible = false">{{ t('common.action.close') }}</el-button>
      <el-button type="primary" :disabled="!labelDialog.url" @click="downloadLabel">{{ t('common.action.download') }}</el-button>
    </template>
  </el-dialog>

  <el-drawer v-model="catDrawer.visible" :title="t(`${NS}.categoriesTitle`)" size="var(--bs-layout-drawer-lg)">
    <div class="cat-search">
      <el-input v-model="catDrawer.q" :placeholder="t(`${NS}.searchPlaceholder`)" @keyup.enter="openCategories" />
      <el-button @click="openCategories">{{ t('common.action.search') }}</el-button>
    </div>
    <el-table v-loading="catDrawer.loading" :data="catDrawer.rows" size="small" border height="100%">
      <el-table-column prop="fullCode" :label="t(`${NS}.field.full_code`)" width="130" />
      <el-table-column prop="gateName" :label="t(`${NS}.field.gate`)" min-width="140" show-overflow-tooltip />
      <el-table-column prop="midName" :label="t(`${NS}.field.mid`)" min-width="140" show-overflow-tooltip />
      <el-table-column prop="subName" :label="t(`${NS}.field.sub`)" min-width="160" show-overflow-tooltip />
      <el-table-column prop="meter" :label="t(`${NS}.field.meter`)" width="80" />
    </el-table>
  </el-drawer>
</template>

<style scoped>
.res-section-title {
  margin: 14px 0 8px;
  font-weight: 600;
}
.res-event-sub {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-secondary);
}
.cat-search {
  display: flex;
  gap: 8px;
  margin-bottom: 10px;
}
.label-body {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
}
.label-qr {
  width: 240px;
  height: 240px;
}
.label-code {
  font-weight: 600;
  word-break: break-all;
  text-align: center;
}
.label-name {
  color: var(--bs-color-fg-secondary);
  text-align: center;
}
</style>
