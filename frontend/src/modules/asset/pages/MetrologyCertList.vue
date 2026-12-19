<script setup lang="ts">
/**
 * 证书版本库（`ast_calibration_cert`，0.45.0）。
 *
 * **修订 = 新建版本**（`archiveAsNewVersion=true`）：旧行 `isLatest=false`、新行 `version+1`；
 * 删除最新版会自动把上一版提升为 latest。附件走统一附件，下载必须带鉴权。
 */
import { computed, reactive, ref } from 'vue'
import { pickTitle } from '@/composables/useDangerDelete'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import ListTable from '@/components/list/ListTable.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import RemoteSelect from '@/components/form/RemoteSelect.vue'
import RowDetailDrawer from '@/components/ledger/RowDetailDrawer.vue'
import { useListPage } from '@/composables/useListPage'
import { useIsMobile } from '@/composables/useIsMobile'
import {
  createCert,
  deleteCert,
  downloadCertFile,
  getCertVersions,
  getInstrumentOptions,
  listCerts,
  ocrCertFile,
  submitCertReview,
  uploadCertFile,
  type CertOcrDraft,
} from '@/api/metrology'
import type { ListColumn } from '@/components/list/types'
import type { MetrologyCertRow } from '@/api/types'

defineOptions({ name: 'MetrologyCertList' })

const NS = 'asset.calibration'
const { t } = useI18n()
const { isMobile } = useIsMobile()

const latestOnly = ref(true)

/* 行详情抽屉（0.82.0 列表查看统一：首列点击 = 查看；关联区走通用端点） */
const viewVisible = ref(false)
const viewRow = ref<MetrologyCertRow | null>(null)

function openView(row: MetrologyCertRow) {
  viewRow.value = row
  viewVisible.value = true
}

const columns: ListColumn[] = [
  // FB202612150010 #10①：本页是自定义 ListTable（不走 LedgerPage 的 field.* 自动派生），
  // 列头必须显式 labelKey，否则回退英文 prop 名（certNo / validTo / hasFile …）
  { prop: 'certNo', labelKey: `${NS}.field.cert_no`, minWidth: 170, showOverflowTooltip: true },
  { prop: 'version', labelKey: `${NS}.field.version_no`, width: 80, slot: 'version' },
  { prop: 'instrumentNo', labelKey: `${NS}.field.instrument_no`, minWidth: 150, showOverflowTooltip: true },
  { prop: 'instrumentName', labelKey: `${NS}.field.instrument_name`, minWidth: 160, showOverflowTooltip: true },
  { prop: 'certTypeText', labelKey: `${NS}.field.calib_type`, width: 90 },
  { prop: 'agencyName', labelKey: `${NS}.field.agency`, minWidth: 150, showOverflowTooltip: true },
  { prop: 'conclusion', labelKey: `${NS}.field.conclusion`, width: 100, slot: 'conclusion' },
  { prop: 'issueDate', labelKey: `${NS}.field.calib_date`, width: 115 },
  { prop: 'validTo', labelKey: `${NS}.field.valid_until`, width: 115 },
  { prop: 'hasFile', labelKey: `${NS}.field.has_file`, width: 90, slot: 'file' },
  { prop: 'status', labelKey: `${NS}.field.status`, width: 110, slot: 'status' },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160 },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: `${NS}.searchLabel`, placeholderKey: `${NS}.searchPlaceholder`, width: 240 },
  {
    key: 'conclusion',
    labelKey: `${NS}.field.conclusion`,
    type: 'select',
    options: [
      { value: 'qualified', label: t(`${NS}.option.conclusion.qualified`) },
      { value: 'limited', label: t(`${NS}.option.conclusion.limited`) },
      { value: 'unqualified', label: t(`${NS}.option.conclusion.unqualified`) },
    ],
    width: 130,
  },
])

const searchModel = ref<Record<string, unknown>>({ q: '' })

const list = useListPage<MetrologyCertRow>({
  fetch: async (params) => listCerts({ ...params, latestOnly: latestOnly.value }),
  defaultStatus: 'all',
})
const { loading, items, pagination } = list

function onSearch() {
  const filters: Record<string, unknown> = {}
  if (searchModel.value.conclusion) filters.conclusion = searchModel.value.conclusion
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

function reload() {
  void list.refresh()
}

/* ---------------- 新建 / 修订 ---------------- */

interface CertForm {
  certNo: string
  instrumentNo: string
  certType: string
  conclusion: string
  issueDate: string
  validTo: string
  uncertainty: string
  limitScope: string
  agencyName: string
  remark: string
  archiveAsNewVersion: boolean
}

const dialog = reactive({ visible: false, saving: false, mode: 'create' as 'create' | 'revision' })
const form = reactive<CertForm>({
  certNo: '',
  instrumentNo: '',
  certType: 'calibrate',
  conclusion: 'qualified',
  issueDate: '',
  validTo: '',
  uncertainty: '',
  limitScope: '',
  agencyName: '',
  remark: '',
  archiveAsNewVersion: true,
})
const ocr = reactive<{ loading: boolean; draft: CertOcrDraft | null }>({ loading: false, draft: null })

function fetchInstruments(q: string) {
  return getInstrumentOptions(q)
    .then((data) => {
      const opts = (data.items ?? []).map((i) => ({ id: i.code, label: `${i.code} · ${i.name}`, sub: i.statusText }))
      // FB202612160003：器具候选为空时给出明确指引——此前空下拉 + 手敲编号被打回
      // 「器具不存在」，证书新建完全死锁且用户不知道该怎么办
      instrumentOptsEmpty.value = opts.length === 0
      return opts
    })
    .catch(() => {
      instrumentOptsEmpty.value = true
      return []
    })
}

/** 器具候选是否为空（证书新建死锁的指路牌，FB202612160003） */
const instrumentOptsEmpty = ref(false)

function resetForm() {
  Object.assign(form, {
    certNo: '',
    instrumentNo: '',
    certType: 'calibrate',
    conclusion: 'qualified',
    issueDate: '',
    validTo: '',
    uncertainty: '',
    limitScope: '',
    agencyName: '',
    remark: '',
    archiveAsNewVersion: true,
  })
  ocr.draft = null
}

function openCreate() {
  resetForm()
  dialog.mode = 'create'
  dialog.visible = true
}

function openRevision(row: MetrologyCertRow) {
  resetForm()
  dialog.mode = 'revision'
  Object.assign(form, {
    certNo: row.certNo,
    instrumentNo: row.instrumentNo,
    certType: row.certType,
    conclusion: row.conclusion,
    issueDate: '',
    validTo: '',
    uncertainty: row.uncertainty,
    limitScope: row.limitScope,
    agencyName: row.agencyName,
    remark: row.remark,
    archiveAsNewVersion: true,
  })
  dialog.visible = true
}

async function onOcrFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  ocr.loading = true
  try {
    const draft = await ocrCertFile(file)
    ocr.draft = draft
    if (draft.empty) {
      ElMessage.warning(draft.reason || t(`${NS}.ocrEmpty`))
      return
    }
    if (draft.certNo) form.certNo = draft.certNo
    if (draft.issueDate) form.issueDate = draft.issueDate
    if (draft.validTo) form.validTo = draft.validTo
    if (draft.conclusion) form.conclusion = draft.conclusion
    if (draft.certType) form.certType = draft.certType
    if (draft.institution) form.agencyName = draft.institution
    ElMessage.success(t(`${NS}.ocrDone`))
  } catch {
    /* http 已提示 */
  } finally {
    ocr.loading = false
    input.value = ''
  }
}

async function save() {
  if (!form.certNo || !form.instrumentNo || !form.issueDate) {
    ElMessage.warning(t(`${NS}.required`))
    return
  }
  dialog.saving = true
  try {
    await createCert({ ...form, archiveAsNewVersion: dialog.mode === 'revision' })
    ElMessage.success(t('common.message.saveSuccess'))
    dialog.visible = false
    reload()
  } catch {
    /* http 已提示 */
  } finally {
    dialog.saving = false
  }
}

/* ---------------- 附件 / 版本 / 删除 ---------------- */

const uploadInput = ref<HTMLInputElement | null>(null)
const uploadTarget = ref<MetrologyCertRow | null>(null)

function pickFile(row: MetrologyCertRow) {
  uploadTarget.value = row
  uploadInput.value?.click()
}

async function onUploadFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  const row = uploadTarget.value
  if (!file || !row) return
  try {
    await uploadCertFile(row.id, file)
    ElMessage.success(t(`${NS}.uploadDone`))
    reload()
  } catch {
    /* http 已提示 */
  } finally {
    input.value = ''
    uploadTarget.value = null
  }
}

const versionDrawer = reactive({ visible: false, loading: false, rows: [] as MetrologyCertRow[], title: '' })

async function openVersions(row: MetrologyCertRow) {
  versionDrawer.visible = true
  versionDrawer.loading = true
  versionDrawer.title = row.certNo
  try {
    versionDrawer.rows = (await getCertVersions(row.certNo)).items ?? []
  } catch {
    versionDrawer.rows = []
  } finally {
    versionDrawer.loading = false
  }
}

function reviewTagType(status: string): 'success' | 'danger' | 'warning' | 'info' {
  if (status === 'effective') return 'success'
  if (status === 'rejected') return 'danger'
  if (status === 'approving') return 'warning'
  return 'info'
}

function rowActions(row: MetrologyCertRow): ActionItem[] {
  const acts: ActionItem[] = [
    { key: 'versions', tip: `${NS}.action.versions`, icon: 'DocumentCopy' },
    { key: 'revision', tip: `${NS}.action.revision`, icon: 'Edit', perm: 'asset:calibration:create' },
    { key: 'upload', tip: `${NS}.action.upload`, icon: 'Upload', perm: 'asset:calibration:upload' },
  ]
  if (row.hasFile) {
    acts.push({ key: 'download', tip: `${NS}.action.download`, icon: 'Download' })
  }
  if (row.status === 'draft') {
    acts.push({ key: 'submit', tip: `${NS}.action.submit`, icon: 'Promotion', perm: 'asset:calibration:submit' })
  }
  acts.push({ key: 'delete', tip: 'common.action.delete', icon: 'Delete', danger: true, perm: 'asset:calibration:delete' , dangerRequest: () => ({ title: pickTitle(row), remove: () => deleteCert(row.id), onDone: async () => { await reload(); }, }) })
  return acts
}

async function onRowAction(key: string, row: MetrologyCertRow) {
  if (key === 'versions') return openVersions(row)
  if (key === 'revision') return openRevision(row)
  if (key === 'upload') return pickFile(row)
  if (key === 'download') return downloadCertFile(row.id, row.fileName || `${row.certNo}.pdf`)
  if (key === 'submit') {
    await submitCertReview(row.id)
    ElMessage.success(t(`${NS}.submitDone`))
    reload()
    return
  }
  if (key === 'delete') {
    await ElMessageBox.confirm(t(`${NS}.deleteConfirm`), t('common.action.delete'), { type: 'warning' })
    await deleteCert(row.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    reload()
  }
}

</script>

<template>
  <ListPage :title="t(`${NS}.title`)" :loading="loading">
    <template #actions>
      <el-button v-permission="'asset:calibration:create'" type="primary" @click="openCreate">
        {{ t(`${NS}.create`) }}
      </el-button>
    </template>

    <template #searchBar>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="onSearch" @reset="onReset" />
    </template>

    <template #toolbar>
      <el-checkbox v-model="latestOnly" @change="reload">{{ t(`${NS}.latestOnly`) }}</el-checkbox>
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
        <template #version="{ row }">
          <el-tag size="small" :type="row.isLatest ? 'success' : 'info'">V{{ row.version }}</el-tag>
        </template>
        <template #conclusion="{ row }">
          <el-tag size="small" :type="row.conclusion === 'unqualified' ? 'danger' : row.conclusion === 'limited' ? 'warning' : 'success'">
            {{ t(`${NS}.option.conclusion.${row.conclusion}`) }}
          </el-tag>
        </template>
        <template #file="{ row }">
          <el-tag v-if="row.hasFile" size="small" type="success">{{ t(`${NS}.fileAttached`) }}</el-tag>
          <span v-else>-</span>
        </template>
        <template #status="{ row }">
          <el-tooltip v-if="row.rejectReason" :content="row.rejectReason">
            <el-tag size="small" :type="reviewTagType(row.status)">{{ t(`${NS}.status.${row.status}`) }}</el-tag>
          </el-tooltip>
          <el-tag v-else size="small" :type="reviewTagType(row.status)">{{ t(`${NS}.status.${row.status}`) }}</el-tag>
        </template>
        <template #certNo="{ row }">
          <el-button link type="primary" @click="openView(row)">{{ row.certNo || '-' }}</el-button>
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
    status-prefix="asset.calibration.status"
    related-kind="ast_calibration_cert"
  />

  <input ref="uploadInput" type="file" class="hidden-input" accept=".pdf,.png,.jpg,.jpeg,.webp" @change="onUploadFile" />

  <el-dialog
    v-model="dialog.visible"
    :title="dialog.mode === 'create' ? t(`${NS}.create`) : t(`${NS}.action.revision`)"
    width="var(--bs-layout-dialog-md)"
    append-to-body
    destroy-on-close
  >
    <el-alert :title="t(`${NS}.revisionTip`)" type="info" :closable="false" class="mb8" />
    <el-form :label-position="isMobile ? 'top' : 'right'" :label-width="isMobile ? undefined : '110px'">
      <el-form-item :label="t(`${NS}.ocrLabel`)">
        <input type="file" accept="application/pdf" @change="onOcrFile" />
        <span v-if="ocr.loading" class="ml8">{{ t(`${NS}.ocrLoading`) }}</span>
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.cert_no`)" required>
        <el-input v-model="form.certNo" :maxlength="64" :disabled="dialog.mode === 'revision'" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.asset_no`)" required>
        <RemoteSelect v-model="form.instrumentNo" :fetch="fetchInstruments" :disabled="dialog.mode === 'revision'" />
        <div v-if="instrumentOptsEmpty" class="cert-empty-hint">{{ t(`${NS}.noInstrumentHint`) }}</div>
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.calib_type`)">
        <el-select v-model="form.certType" style="width: 100%">
          <el-option :label="t(`${NS}.option.calib_type.verify`)" value="verify" />
          <el-option :label="t(`${NS}.option.calib_type.calibrate`)" value="calibrate" />
          <el-option :label="t(`${NS}.option.calib_type.check`)" value="check" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.agency`)">
        <el-input v-model="form.agencyName" :maxlength="128" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.conclusion`)" required>
        <el-select v-model="form.conclusion" style="width: 100%">
          <el-option :label="t(`${NS}.option.conclusion.qualified`)" value="qualified" />
          <el-option :label="t(`${NS}.option.conclusion.limited`)" value="limited" />
          <el-option :label="t(`${NS}.option.conclusion.unqualified`)" value="unqualified" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.calib_date`)" required>
        <el-date-picker v-model="form.issueDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.valid_until`)">
        <el-date-picker v-model="form.validTo" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
      </el-form-item>
      <el-form-item v-if="form.conclusion === 'limited'" :label="t(`${NS}.field.limit_scope`)" required>
        <el-input v-model="form.limitScope" :maxlength="300" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.uncertainty`)">
        <el-input v-model="form.uncertainty" :maxlength="128" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.remark`)">
        <el-input v-model="form.remark" type="textarea" :rows="2" :maxlength="500" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="dialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="dialog.saving" @click="save">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>

  <el-drawer v-model="versionDrawer.visible" :title="versionDrawer.title" size="var(--bs-layout-drawer-md)">
    <div v-loading="versionDrawer.loading">
      <el-table :data="versionDrawer.rows" size="small" border>
        <el-table-column prop="version" :label="t(`${NS}.version`)" width="70">
          <template #default="{ row }">V{{ row.version }}</template>
        </el-table-column>
        <el-table-column prop="conclusionText" :label="t(`${NS}.field.conclusion`)" width="90" />
        <el-table-column prop="issueDate" :label="t(`${NS}.field.calib_date`)" width="110" />
        <el-table-column prop="validTo" :label="t(`${NS}.field.valid_until`)" width="110" />
        <el-table-column prop="isLatest" :label="t(`${NS}.latest`)" width="80">
          <template #default="{ row }">
            <el-tag v-if="row.isLatest" size="small" type="success">{{ t(`${NS}.yes`) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="fileName" :label="t(`${NS}.fileName`)" min-width="160" show-overflow-tooltip />
      </el-table>
    </div>
  </el-drawer>
</template>

<style scoped>
.hidden-input {
  display: none;
}
.mb8 {
  margin-bottom: 8px;
}
.ml8 {
  margin-left: 8px;
  color: var(--bs-color-fg-secondary);
}
.cert-empty-hint {
  margin-top: 4px;
  font-size: var(--bs-typography-font-size-xs);
  line-height: 1.5;
  color: var(--bs-color-fg-muted);
}
</style>
