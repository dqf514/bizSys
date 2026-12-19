<script setup lang="ts">
/**
 * 检测任务 / 报告登记（0.47.0）。
 *
 * **登记即拦截**：设备停用 / 计量超期 / 限用越界时后端返回 `97025`，
 * 但拦截尝试仍会以 `blocked` 行落库（便于复盘），页面随即刷新列表。
 */
import { reactive, ref } from 'vue'
import { pickTitle } from '@/composables/useDangerDelete'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import ListTable from '@/components/list/ListTable.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import RemoteSelect from '@/components/form/RemoteSelect.vue'
import RowDetailDrawer from '@/components/ledger/RowDetailDrawer.vue'
import { useListPage } from '@/composables/useListPage'
import { useIsMobile } from '@/composables/useIsMobile'
import {
  createDetectionTask,
  deleteDetectionTask,
  getDetectionCounts,
  listDetectionTasks,
  registerDetectionReport,
} from '@/api/compliance'
import { getResourceOptions } from '@/api/metrology'
import type { ListColumn } from '@/components/list/types'
import type { DetectionTaskRow } from '@/api/types'

defineOptions({ name: 'MetrologyDetectionList' })

const NS = 'asset.metrologyDetection'
const { t } = useI18n()
const { isMobile } = useIsMobile()

/* 行详情抽屉（0.82.0 列表查看统一：首列点击 = 查看） */
const viewVisible = ref(false)
const viewRow = ref<DetectionTaskRow | null>(null)

function openView(row: DetectionTaskRow) {
  viewRow.value = row
  viewVisible.value = true
}

const columns: ListColumn[] = [
  { prop: 'taskNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'resourceCode', minWidth: 170, showOverflowTooltip: true },
  { prop: 'resourceName', minWidth: 160, showOverflowTooltip: true },
  { prop: 'project', minWidth: 160, showOverflowTooltip: true },
  { prop: 'paramScope', minWidth: 140, showOverflowTooltip: true },
  { prop: 'startedAt', width: 115 },
  { prop: 'reportNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'status', width: 100, slot: 'status' },
  { prop: 'blockReason', minWidth: 220, slot: 'blockReason' },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160 },
]

const searchFields: SearchField[] = [
  { key: 'q', labelKey: `${NS}.searchLabel`, placeholderKey: `${NS}.searchPlaceholder`, width: 250 },
]

const searchModel = ref<Record<string, unknown>>({ q: '' })
const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', label: t('common.action.all'), count: 0 },
  { value: 'open', label: t(`${NS}.status.open`), count: 0 },
  { value: 'closed', label: t(`${NS}.status.closed`), count: 0 },
  { value: 'blocked', label: t(`${NS}.status.blocked`), count: 0 },
])

const list = useListPage<DetectionTaskRow>({
  fetch: async (params) => {
    const data = await listDetectionTasks(params)
    void refreshCounts()
    return data
  },
  defaultStatus: 'all',
})
const { loading, items, query, pagination } = list

async function refreshCounts() {
  try {
    const counts = await getDetectionCounts()
    statusTabs.value = statusTabs.value.map((tab) => ({
      ...tab,
      count: tab.value === 'all' ? counts.all : counts[tab.value] || 0,
    }))
  } catch {
    /* 统计失败不影响列表 */
  }
}

function onSearch() {
  list.query.q = String(searchModel.value.q || '')
  void list.search()
}

function onReset() {
  searchModel.value = { q: '' }
  list.query.q = ''
  void list.reset()
}

function fetchResources(q: string) {
  return getResourceOptions(q).then((data) =>
    (data.items ?? []).map((r) => ({ id: r.code, label: `${r.code} · ${r.name}`, sub: r.objectType })),
  )
}

/* ---------------- 登记 ---------------- */

interface DetectionForm {
  resourceCode: string
  project: string
  paramScope: string
  startedAt: string
  endedAt: string
  remark: string
}

const createDialog = reactive({ visible: false, saving: false })
const form = reactive<DetectionForm>({
  resourceCode: '',
  project: '',
  paramScope: '',
  startedAt: '',
  endedAt: '',
  remark: '',
})

function openCreate() {
  Object.assign(form, { resourceCode: '', project: '', paramScope: '', startedAt: '', endedAt: '', remark: '' })
  createDialog.visible = true
}

async function saveCreate() {
  if (!form.resourceCode) {
    ElMessage.warning(t(`${NS}.required`))
    return
  }
  createDialog.saving = true
  try {
    await createDetectionTask({ ...form })
    ElMessage.success(t('common.message.saveSuccess'))
    createDialog.visible = false
    await list.refresh()
  } catch {
    // 被拦截时 blocked 行已落库，刷新让用户看到原因
    await list.refresh()
  } finally {
    createDialog.saving = false
  }
}

/* ---------------- 登记报告 ---------------- */

const reportDialog = reactive({ visible: false, saving: false, id: 0, reportNo: '' })

function openReport(row: DetectionTaskRow) {
  reportDialog.id = row.id
  reportDialog.reportNo = row.reportNo || ''
  reportDialog.visible = true
}

async function submitReport() {
  if (!reportDialog.reportNo) {
    ElMessage.warning(t(`${NS}.requiredReport`))
    return
  }
  reportDialog.saving = true
  try {
    await registerDetectionReport(reportDialog.id, reportDialog.reportNo)
    ElMessage.success(t('common.message.saveSuccess'))
    reportDialog.visible = false
    await list.refresh()
  } catch {
    await list.refresh()
  } finally {
    reportDialog.saving = false
  }
}

function rowActions(row: DetectionTaskRow): ActionItem[] {
  const acts: ActionItem[] = []
  if (row.status === 'open' && !row.reportNo) {
    acts.push({ key: 'report', tip: `${NS}.action.report`, icon: 'Document', perm: 'asset:metrologyDetection:edit' })
  }
  if (!row.reportNo) {
    acts.push({ key: 'delete', tip: 'common.action.delete', icon: 'Delete', danger: true, perm: 'asset:metrologyDetection:delete' , dangerRequest: () => ({ title: pickTitle(row), remove: () => deleteDetectionTask(row.id), onDone: async () => { await list.refresh(); }, }) })
  }
  return acts
}

async function onRowAction(key: string, row: DetectionTaskRow) {
  if (key === 'report') return openReport(row)
  if (key === 'delete') {
    await ElMessageBox.confirm(t(`${NS}.deleteConfirm`), t('common.action.delete'), { type: 'warning' })
    await deleteDetectionTask(row.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    await list.refresh()
  }
}
</script>

<template>
  <ListPage :title="t(`${NS}.title`)" :loading="loading">
    <template #actions>
      <el-button v-permission="'asset:metrologyDetection:create'" type="primary" @click="openCreate">
        {{ t(`${NS}.create`) }}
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
        <template #status="{ row }">
          <el-tag size="small" :type="row.status === 'blocked' ? 'danger' : row.status === 'closed' ? 'success' : 'info'">
            {{ t(`${NS}.status.${row.status}`) }}
          </el-tag>
        </template>
        <template #blockReason="{ row }">
          <span :class="{ 'mt-danger': row.status === 'blocked' }">{{ row.blockReason || '-' }}</span>
        </template>
        <template #taskNo="{ row }">
          <el-button link type="primary" @click="openView(row)">{{ row.taskNo || '-' }}</el-button>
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

  <RowDetailDrawer
    v-model="viewVisible"
    :row="viewRow"
    :columns="columns"
    status-prefix="asset.metrologyDetection.status"
  />

  <el-dialog v-model="createDialog.visible" :title="t(`${NS}.create`)" width="var(--bs-layout-dialog-md)" append-to-body>
    <el-alert :title="t(`${NS}.tip`)" type="info" :closable="false" class="mb8" />
    <el-form :label-position="isMobile ? 'top' : 'right'" :label-width="isMobile ? undefined : '120px'">
      <el-form-item :label="t(`${NS}.field.resource_code`)" required>
        <RemoteSelect v-model="form.resourceCode" :fetch="fetchResources" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.project`)"><el-input v-model="form.project" :maxlength="200" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.param_scope`)">
        <el-input v-model="form.paramScope" :maxlength="200" :placeholder="t(`${NS}.paramPlaceholder`)" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.started_at`)">
        <el-date-picker v-model="form.startedAt" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.remark`)"><el-input v-model="form.remark" type="textarea" :rows="2" :maxlength="300" /></el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="createDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="createDialog.saving" @click="saveCreate">{{ t('common.action.submit') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="reportDialog.visible" :title="t(`${NS}.action.report`)" width="var(--bs-layout-dialog-xs)" append-to-body>
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.field.report_no`)" required>
        <el-input v-model="reportDialog.reportNo" :maxlength="60" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="reportDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="reportDialog.saving" @click="submitReport">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.mt-danger {
  color: var(--bs-color-semantic-danger);
}
.mb8 {
  margin-bottom: 8px;
}
</style>
