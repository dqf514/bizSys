<script setup lang="ts">
/**
 * 标准物质（CRM，0.45.0 B1b）。
 *
 * - 批次：定值日期 / 有效期 / 库存 / 安全库存 / 效期分级；
 * - 领用：提交后待复核，**复核人必须与领用人不同**；通过才扣库存。
 */
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import ListTable from '@/components/list/ListTable.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import RemoteSelect from '@/components/form/RemoteSelect.vue'
import RowDetailDrawer from '@/components/ledger/RowDetailDrawer.vue'
import { useListPage } from '@/composables/useListPage'
import { useIsMobile } from '@/composables/useIsMobile'
import { crmBatchApi, crmIssueApi, getCrmBatchOptions, getCrmSummary, reviewCrmIssue } from '@/api/metrology'
import type { ListColumn } from '@/components/list/types'
import type { CrmBatchRow, CrmIssueRow } from '@/api/types'

defineOptions({ name: 'MetrologyCrmList' })

/* 行详情抽屉（0.82.0 列表查看统一：批次首列点击 = 查看；关联区 = 领用记录） */
const viewVisible = ref(false)
const viewRow = ref<CrmBatchRow | null>(null)

function openView(row: CrmBatchRow) {
  viewRow.value = row
  viewVisible.value = true
}

const NS = 'asset.metrologyCrm'
const { t } = useI18n()
const { isMobile } = useIsMobile()
const tab = ref<'batch' | 'issue'>('batch')
const summary = ref<Record<string, number>>({})

const batchColumns: ListColumn[] = [
  { prop: 'batchNo', minWidth: 170, showOverflowTooltip: true },
  { prop: 'materialName', minWidth: 180, showOverflowTooltip: true },
  { prop: 'level', width: 90 },
  { prop: 'certifiedDate', width: 115 },
  { prop: 'expiryDate', width: 115 },
  { prop: 'days', width: 90 },
  { prop: 'expiryLevel', width: 110, slot: 'expiryLevel' },
  { prop: 'stockQty', width: 100, slot: 'stock' },
  { prop: 'unit', width: 70 },
  { prop: 'minStock', width: 90 },
  { prop: 'status', width: 90, slot: 'status' },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160 },
]

const issueColumns: ListColumn[] = [
  { prop: 'issueNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'batchNo', minWidth: 160, showOverflowTooltip: true },
  { prop: 'materialName', minWidth: 160, showOverflowTooltip: true },
  { prop: 'qty', width: 90 },
  { prop: 'unit', width: 70 },
  { prop: 'usedBy', width: 110 },
  { prop: 'issueDate', width: 115 },
  { prop: 'reviewStatusText', width: 110, slot: 'reviewStatus' },
  { prop: 'reviewer', width: 110 },
  { prop: 'stockAfter', width: 110 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160 },
]

const batchTabs = ref<StatusTabItem[]>([
  { value: 'all', label: t('common.action.all'), count: 0 },
  { value: 'active', label: t(`${NS}.status.active`), count: 0 },
  { value: 'expired', label: t(`${NS}.status.expired`), count: 0 },
  { value: 'disabled', label: t(`${NS}.status.disabled`), count: 0 },
])

const issueTabs = ref<StatusTabItem[]>([
  { value: 'all', label: t('common.action.all'), count: 0 },
  { value: 'pending', label: t(`${NS}.review.pending`), count: 0 },
  { value: 'approved', label: t(`${NS}.review.approved`), count: 0 },
  { value: 'rejected', label: t(`${NS}.review.rejected`), count: 0 },
])

const batches = useListPage<CrmBatchRow>({
  fetch: async (params) => {
    const data = await crmBatchApi.list(params)
    void refreshBatchCounts()
    return data
  },
  exportFn: (params) => crmBatchApi.exportList(params),
  defaultStatus: 'all',
})
const issues = useListPage<CrmIssueRow>({
  fetch: async (params) => {
    const data = await crmIssueApi.list(params)
    void refreshIssueCounts()
    return data
  },
  exportFn: (params) => crmIssueApi.exportList(params),
  defaultStatus: 'all',
})

async function refreshBatchCounts() {
  await batches.loadCounts(() => crmBatchApi.counts(), batchTabs.value)
}
async function refreshIssueCounts() {
  await issues.loadCounts(() => crmIssueApi.counts(), issueTabs.value)
}

async function refreshSummary() {
  try {
    summary.value = await getCrmSummary()
  } catch {
    summary.value = {}
  }
}

function fetchBatches(q: string) {
  return getCrmBatchOptions(q).then((data) =>
    (data.items ?? []).map((i) => ({
      id: String(i.code),
      label: `${i.code} · ${i.name}`,
      sub: `${i.stockQty ?? 0} ${i.unit ?? ''}`,
    })),
  )
}

/* ---------------- 批次 ---------------- */

interface BatchForm {
  batchNo: string
  materialName: string
  level: string
  certifiedDate: string
  expiryDate: string
  stockQty: number
  minStock: number
  unit: string
  manufacturer: string
  storage: string
  certNo: string
  remark: string
}

const batchDialog = reactive({ visible: false, saving: false, id: 0 })
const batchForm = reactive<BatchForm>({
  batchNo: '',
  materialName: '',
  level: '',
  certifiedDate: '',
  expiryDate: '',
  stockQty: 0,
  minStock: 0,
  unit: '',
  manufacturer: '',
  storage: '',
  certNo: '',
  remark: '',
})

function resetBatchForm() {
  Object.assign(batchForm, {
    batchNo: '',
    materialName: '',
    level: '',
    certifiedDate: '',
    expiryDate: '',
    stockQty: 0,
    minStock: 0,
    unit: '',
    manufacturer: '',
    storage: '',
    certNo: '',
    remark: '',
  })
}

function openBatchCreate() {
  resetBatchForm()
  batchDialog.id = 0
  batchDialog.visible = true
}

function openBatchEdit(row: CrmBatchRow) {
  resetBatchForm()
  batchDialog.id = row.id
  Object.assign(batchForm, {
    batchNo: row.batchNo,
    materialName: row.materialName,
    level: row.level,
    expiryDate: row.expiryDate,
    stockQty: row.stockQty,
    minStock: row.minStock,
    unit: row.unit,
    remark: row.remark,
  })
  batchDialog.visible = true
}

async function saveBatch() {
  if (!batchForm.batchNo || !batchForm.materialName) {
    ElMessage.warning(t(`${NS}.requiredBatch`))
    return
  }
  batchDialog.saving = true
  try {
    if (batchDialog.id) {
      await crmBatchApi.update(batchDialog.id, { ...batchForm })
    } else {
      await crmBatchApi.create({ ...batchForm })
    }
    ElMessage.success(t('common.message.saveSuccess'))
    batchDialog.visible = false
    await batches.refresh()
    await refreshBatchCounts()
    await refreshSummary()
  } catch {
    /* http 已提示 */
  } finally {
    batchDialog.saving = false
  }
}

/* ---------------- 领用 ---------------- */

interface IssueForm {
  batchNo: string
  qty: number
  unit: string
  usedBy: string
  purpose: string
  issueDate: string
  remark: string
}

const issueDialog = reactive({ visible: false, saving: false })
const issueForm = reactive<IssueForm>({
  batchNo: '',
  qty: 1,
  unit: '',
  usedBy: '',
  purpose: '',
  issueDate: '',
  remark: '',
})

function openIssueCreate(batch?: CrmBatchRow) {
  Object.assign(issueForm, {
    batchNo: batch?.batchNo || '',
    qty: 1,
    unit: batch?.unit || '',
    usedBy: '',
    purpose: '',
    issueDate: '',
    remark: '',
  })
  issueDialog.visible = true
}

async function saveIssue() {
  if (!issueForm.batchNo || !issueForm.qty) {
    ElMessage.warning(t(`${NS}.requiredIssue`))
    return
  }
  issueDialog.saving = true
  try {
    await crmIssueApi.create({ ...issueForm })
    ElMessage.success(t('common.message.saveSuccess'))
    issueDialog.visible = false
    tab.value = 'issue'
    await issues.refresh()
    await refreshIssueCounts()
    await refreshSummary()
  } catch {
    /* http 已提示 */
  } finally {
    issueDialog.saving = false
  }
}

const reviewDialog = reactive({ visible: false, saving: false, id: 0, approve: true, remark: '' })

function openReview(row: CrmIssueRow) {
  reviewDialog.id = row.id
  reviewDialog.approve = true
  reviewDialog.remark = ''
  reviewDialog.visible = true
}

async function submitReview() {
  reviewDialog.saving = true
  try {
    await reviewCrmIssue(reviewDialog.id, { approve: reviewDialog.approve, remark: reviewDialog.remark })
    ElMessage.success(t('common.message.saveSuccess'))
    reviewDialog.visible = false
    await issues.refresh()
    await refreshIssueCounts()
    await refreshSummary()
  } catch {
    /* http 已提示 */
  } finally {
    reviewDialog.saving = false
  }
}

function batchActions(row: CrmBatchRow): ActionItem[] {
  const acts: ActionItem[] = [
    { key: 'edit', tip: 'common.action.edit', icon: 'Edit', perm: 'asset:metrologyCrm:edit' },
    { key: 'issue', tip: `${NS}.action.issue`, icon: 'Promotion', perm: 'asset:metrologyCrm:create' },
  ]
  if (row.status !== 'disabled') {
    acts.push({
      key: 'delete',
      tip: 'common.action.delete',
      icon: 'Delete',
      danger: true,
      perm: 'asset:metrologyCrm:delete',
      dangerRequest: () => ({
        title: row.batchNo,
        remove: () => crmBatchApi.remove(row.id),
        onDone: async () => {
          await batches.refresh()
          await refreshBatchCounts()
          await refreshSummary()
        },
      }),
    })
  }
  return acts
}

async function onBatchAction(key: string, row: CrmBatchRow) {
  if (key === 'edit') return openBatchEdit(row)
  if (key === 'issue') return openIssueCreate(row)
  if (key === 'delete') {
    await ElMessageBox.confirm(t(`${NS}.deleteBatchConfirm`), t('common.action.delete'), { type: 'warning' })
    await crmBatchApi.remove(row.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    await batches.refresh()
    await refreshBatchCounts()
    await refreshSummary()
  }
}

function issueActions(row: CrmIssueRow): ActionItem[] {
  const acts: ActionItem[] = []
  if (row.status === 'pending') {
    acts.push({ key: 'review', tip: `${NS}.action.review`, icon: 'CircleCheck', perm: 'asset:metrologyCrm:edit' })
  }
  if (row.status !== 'approved') {
    acts.push({
      key: 'delete',
      tip: 'common.action.delete',
      icon: 'Delete',
      danger: true,
      perm: 'asset:metrologyCrm:delete',
      dangerRequest: () => ({
        title: row.issueNo,
        remove: () => crmIssueApi.remove(row.id),
        onDone: async () => {
          await issues.refresh()
          await refreshIssueCounts()
        },
      }),
    })
  }
  return acts
}

async function onIssueAction(key: string, row: CrmIssueRow) {
  if (key === 'review') return openReview(row)
  if (key === 'delete') {
    await ElMessageBox.confirm(t(`${NS}.deleteIssueConfirm`), t('common.action.delete'), { type: 'warning' })
    await crmIssueApi.remove(row.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    await issues.refresh()
    await refreshIssueCounts()
  }
}

onMounted(() => {
  void refreshSummary()
})
</script>

<template>
  <div class="bs-page bs-page--fill">
    <div class="crm-stats">
      <div class="crm-stat"><span>{{ t(`${NS}.stat.total`) }}</span><strong>{{ summary.totalBatches ?? '-' }}</strong></div>
      <div class="crm-stat"><span>{{ t(`${NS}.stat.expiring`) }}</span><strong class="warn">{{ summary.expiring90 ?? '-' }}</strong></div>
      <div class="crm-stat"><span>{{ t(`${NS}.stat.expired`) }}</span><strong class="danger">{{ summary.expired ?? '-' }}</strong></div>
      <div class="crm-stat"><span>{{ t(`${NS}.stat.pending`) }}</span><strong>{{ summary.pendingReview ?? '-' }}</strong></div>
    </div>

    <el-tabs v-model="tab" class="crm-tabs">
      <el-tab-pane :label="t(`${NS}.tabBatch`)" name="batch">
        <ListPage :title="t(`${NS}.batchTitle`)" :loading="batches.loading.value">
          <template #actions>
            <el-button v-permission="'asset:metrologyCrm:create'" type="primary" @click="openBatchCreate">
              {{ t(`${NS}.createBatch`) }}
            </el-button>
            <el-button v-permission="'asset:metrologyCrm:export'" @click="batches.exportList()">
              {{ t('common.action.export') }}
            </el-button>
          </template>
          <template #statusTabs>
            <StatusTabs :tabs="batchTabs" :model-value="String(batches.query.status)" @update:model-value="batches.setStatus" />
          </template>
          <template #table>
            <ListTable
              :columns="batchColumns"
              :data="batches.items.value"
              :loading="batches.loading.value"
              :total="batches.pagination.value.total"
              :page="batches.pagination.value.page"
              :size="batches.pagination.value.size"
              row-key="id"
              @update:page="batches.setPage"
              @update:size="batches.setSize"
            >
              <template #batchNo="{ row }">
                <el-button link type="primary" @click="openView(row)">{{ row.batchNo || '-' }}</el-button>
              </template>
              <template #expiryLevel="{ row }">
                <el-tag size="small" :type="['expired', 'disabled', 'critical'].includes(row.expiryLevel) ? 'danger' : ['warn', 'notice'].includes(row.expiryLevel) ? 'warning' : 'success'">
                  {{ t(`${NS}.expiryLevel.${row.expiryLevel}`) }}
                </el-tag>
              </template>
              <template #stock="{ row }">
                <span :class="{ 'crm-low': row.lowStock }">{{ row.stockQty }} {{ row.unit }}</span>
              </template>
              <template #status="{ row }">
                <el-tag size="small" :type="row.status === 'active' ? 'success' : row.status === 'expired' ? 'warning' : 'info'">
                  {{ t(`${NS}.status.${row.status}`) }}
                </el-tag>
              </template>
              <template #extraColumns>
                <el-table-column :label="t('common.action.operate')" width="110" fixed="right">
                  <template #default="{ row }">
                    <ActionBar :actions="batchActions(row)" @select="(k: string) => onBatchAction(k, row)" />
                  </template>
                </el-table-column>
              </template>
              <template #cardFooter="{ row }">
                <ActionBar :actions="batchActions(row)" @select="(k: string) => onBatchAction(k, row)" />
              </template>
            </ListTable>
          </template>
        </ListPage>
      </el-tab-pane>

      <el-tab-pane :label="t(`${NS}.tabIssue`)" name="issue">
        <ListPage :title="t(`${NS}.issueTitle`)" :loading="issues.loading.value">
          <template #actions>
            <el-button v-permission="'asset:metrologyCrm:create'" type="primary" @click="openIssueCreate()">
              {{ t(`${NS}.createIssue`) }}
            </el-button>
            <el-button v-permission="'asset:metrologyCrm:export'" @click="issues.exportList()">
              {{ t('common.action.export') }}
            </el-button>
          </template>
          <template #statusTabs>
            <StatusTabs :tabs="issueTabs" :model-value="String(issues.query.status)" @update:model-value="issues.setStatus" />
          </template>
          <template #table>
            <ListTable
              :columns="issueColumns"
              :data="issues.items.value"
              :loading="issues.loading.value"
              :total="issues.pagination.value.total"
              :page="issues.pagination.value.page"
              :size="issues.pagination.value.size"
              row-key="id"
              @update:page="issues.setPage"
              @update:size="issues.setSize"
            >
              <template #reviewStatus="{ row }">
                <el-tag size="small" :type="row.status === 'approved' ? 'success' : row.status === 'rejected' ? 'danger' : 'warning'">
                  {{ row.reviewStatusText }}
                </el-tag>
              </template>
              <template #extraColumns>
                <el-table-column :label="t('common.action.operate')" width="110" fixed="right">
                  <template #default="{ row }">
                    <ActionBar :actions="issueActions(row)" @select="(k: string) => onIssueAction(k, row)" />
                  </template>
                </el-table-column>
              </template>
              <template #cardFooter="{ row }">
                <ActionBar :actions="issueActions(row)" @select="(k: string) => onIssueAction(k, row)" />
              </template>
            </ListTable>
          </template>
        </ListPage>
      </el-tab-pane>
    </el-tabs>
  </div>

  <RowDetailDrawer
    v-model="viewVisible"
    :row="viewRow"
    :columns="batchColumns"
    status-prefix="asset.metrologyCrm.status"
    related-kind="ast_crm_batch"
  />

  <el-dialog v-model="batchDialog.visible" :title="batchDialog.id ? t(`${NS}.editBatch`) : t(`${NS}.createBatch`)" width="var(--bs-layout-dialog-md)" append-to-body>
    <el-form :label-position="isMobile ? 'top' : 'right'" :label-width="isMobile ? undefined : '110px'">
      <el-form-item :label="t(`${NS}.field.batch_no`)" required><el-input v-model="batchForm.batchNo" :maxlength="64" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.material_name`)" required><el-input v-model="batchForm.materialName" :maxlength="128" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.expiry_date`)"><el-date-picker v-model="batchForm.expiryDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.stock_qty`)"><el-input-number v-model="batchForm.stockQty" :min="0" controls-position="right" style="width: 100%" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.min_stock`)"><el-input-number v-model="batchForm.minStock" :min="0" controls-position="right" style="width: 100%" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.unit`)"><el-input v-model="batchForm.unit" :maxlength="16" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.manufacturer`)"><el-input v-model="batchForm.manufacturer" :maxlength="128" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.storage`)"><el-input v-model="batchForm.storage" :maxlength="128" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.cert_no`)"><el-input v-model="batchForm.certNo" :maxlength="128" /></el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="batchDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="batchDialog.saving" @click="saveBatch">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="issueDialog.visible" :title="t(`${NS}.createIssue`)" width="var(--bs-layout-dialog-sm)" append-to-body>
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.field.batch_no`)" required><RemoteSelect v-model="issueForm.batchNo" :fetch="fetchBatches" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.qty`)" required><el-input-number v-model="issueForm.qty" :min="0.001" controls-position="right" style="width: 100%" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.used_by`)"><el-input v-model="issueForm.usedBy" :maxlength="64" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.purpose`)"><el-input v-model="issueForm.purpose" :maxlength="255" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.issue_date`)"><el-date-picker v-model="issueForm.issueDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" /></el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="issueDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="issueDialog.saving" @click="saveIssue">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="reviewDialog.visible" :title="t(`${NS}.action.review`)" width="var(--bs-layout-dialog-xs)" append-to-body>
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.field.review_result`)">
        <el-radio-group v-model="reviewDialog.approve">
          <el-radio :value="true">{{ t(`${NS}.review.approved`) }}</el-radio>
          <el-radio :value="false">{{ t(`${NS}.review.rejected`) }}</el-radio>
        </el-radio-group>
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.review_remark`)"><el-input v-model="reviewDialog.remark" type="textarea" :rows="2" /></el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="reviewDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="reviewDialog.saving" @click="submitReview">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.crm-stats {
  display: flex;
  gap: 12px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}
.crm-stat {
  min-width: 120px;
  padding: 8px 12px;
  border: 1px solid var(--bs-color-border-default);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-secondary);
}
.crm-stat strong {
  font-size: var(--bs-typography-font-size-xl);
  color: var(--bs-color-fg-default);
}
.crm-stat strong.warn {
  color: var(--bs-color-semantic-warning);
}
.crm-stat strong.danger {
  color: var(--bs-color-semantic-danger);
}
.crm-low {
  color: var(--bs-color-semantic-danger);
  font-weight: 600;
}
.crm-tabs {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
</style>
