<script setup lang="ts">
/**
 * 影响追溯（0.47.0）：设备异常 → 找出窗口内登记的检测报告 → 判定受影响 / 无影响 / 复测。
 */
import { reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import ListTable from '@/components/list/ListTable.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import RemoteSelect from '@/components/form/RemoteSelect.vue'
import { useListPage } from '@/composables/useListPage'
import { useIsMobile } from '@/composables/useIsMobile'
import {
  closeImpactTrace,
  createImpactTrace,
  getImpactCounts,
  getImpactTrace,
  listImpactTraces,
} from '@/api/compliance'
import { getResourceOptions } from '@/api/metrology'
import type { ListColumn } from '@/components/list/types'
import type { ImpactTraceItemRow, ImpactTraceRow } from '@/api/types'

defineOptions({ name: 'MetrologyImpactList' })

const NS = 'asset.metrologyImpact'
const { t } = useI18n()
const { isMobile } = useIsMobile()

const columns: ListColumn[] = [
  { prop: 'traceNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'resourceCode', minWidth: 170, showOverflowTooltip: true },
  { prop: 'resourceName', minWidth: 160, showOverflowTooltip: true },
  { prop: 'sourceType', width: 100, slot: 'sourceType' },
  { prop: 'sourceRef', minWidth: 140, showOverflowTooltip: true },
  { prop: 'windowFrom', width: 110 },
  { prop: 'windowTo', width: 110 },
  { prop: 'owner', width: 110 },
  { prop: 'status', width: 90, slot: 'status' },
  { prop: 'conclusion', width: 110, slot: 'conclusion' },
  { prop: 'affectedReports', minWidth: 180, showOverflowTooltip: true },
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
])

const list = useListPage<ImpactTraceRow>({
  fetch: async (params) => {
    const data = await listImpactTraces(params)
    void refreshCounts()
    return data
  },
  defaultStatus: 'all',
})
const { loading, items, query, pagination } = list

async function refreshCounts() {
  try {
    const counts = await getImpactCounts()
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

/* ---------------- 新建 ---------------- */

interface ImpactForm {
  resourceCode: string
  sourceType: string
  sourceRef: string
  windowFrom: string
  windowTo: string
  owner: string
  remark: string
}

const createDialog = reactive({ visible: false, saving: false })
const form = reactive<ImpactForm>({
  resourceCode: '',
  sourceType: 'fault',
  sourceRef: '',
  windowFrom: '',
  windowTo: '',
  owner: '',
  remark: '',
})

function openCreate() {
  Object.assign(form, {
    resourceCode: '',
    sourceType: 'fault',
    sourceRef: '',
    windowFrom: '',
    windowTo: '',
    owner: '',
    remark: '',
  })
  createDialog.visible = true
}

async function saveCreate() {
  if (!form.resourceCode) {
    ElMessage.warning(t(`${NS}.required`))
    return
  }
  createDialog.saving = true
  try {
    await createImpactTrace({ ...form })
    ElMessage.success(t('common.message.saveSuccess'))
    createDialog.visible = false
    await list.refresh()
  } catch {
    /* http 已提示 */
  } finally {
    createDialog.saving = false
  }
}

/* ---------------- 关闭 / 详情 ---------------- */

const closeDialog = reactive({ visible: false, saving: false, id: 0, conclusion: 'no_impact', affectedReports: '', remark: '' })

function openClose(row: ImpactTraceRow) {
  closeDialog.id = row.id
  closeDialog.conclusion = row.conclusion || 'no_impact'
  closeDialog.affectedReports = row.affectedReports || ''
  closeDialog.remark = ''
  closeDialog.visible = true
}

async function submitClose() {
  closeDialog.saving = true
  try {
    await closeImpactTrace(closeDialog.id, {
      conclusion: closeDialog.conclusion,
      affectedReports: closeDialog.affectedReports,
      remark: closeDialog.remark,
    })
    ElMessage.success(t('common.message.saveSuccess'))
    closeDialog.visible = false
    await list.refresh()
  } catch {
    /* http 已提示 */
  } finally {
    closeDialog.saving = false
  }
}

const detailDrawer = reactive({ visible: false, loading: false, row: null as ImpactTraceRow | null, items: [] as ImpactTraceItemRow[] })

async function openDetail(row: ImpactTraceRow) {
  detailDrawer.visible = true
  detailDrawer.loading = true
  try {
    const data = await getImpactTrace(row.id)
    detailDrawer.row = data
    detailDrawer.items = data.items ?? []
  } catch {
    detailDrawer.row = null
  } finally {
    detailDrawer.loading = false
  }
}

function rowActions(row: ImpactTraceRow): ActionItem[] {
  const acts: ActionItem[] = [{ key: 'detail', tip: 'common.action.view', icon: 'View' }]
  if (row.status === 'open') {
    acts.push({ key: 'close', tip: `${NS}.action.close`, icon: 'CircleCheck', perm: 'asset:metrologyImpact:edit' })
  }
  return acts
}

async function onRowAction(key: string, row: ImpactTraceRow) {
  if (key === 'detail') return openDetail(row)
  if (key === 'close') return openClose(row)
}
</script>

<template>
  <ListPage :title="t(`${NS}.title`)" :loading="loading">
    <template #actions>
      <el-button v-permission="'asset:metrologyImpact:create'" type="primary" @click="openCreate">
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
        <template #sourceType="{ row }">{{ t(`${NS}.source.${row.sourceType || 'other'}`) }}</template>
        <template #status="{ row }">
          <el-tag size="small" :type="row.status === 'closed' ? 'success' : 'info'">
            {{ t(`${NS}.status.${row.status}`) }}
          </el-tag>
        </template>
        <template #conclusion="{ row }">
          <el-tag v-if="row.conclusion" size="small" :type="row.conclusion === 'no_impact' ? 'success' : 'warning'">
            {{ t(`${NS}.conclusion.${row.conclusion}`) }}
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

  <el-dialog v-model="createDialog.visible" :title="t(`${NS}.create`)" width="var(--bs-layout-dialog-md)" append-to-body>
    <el-form :label-position="isMobile ? 'top' : 'right'" :label-width="isMobile ? undefined : '120px'">
      <el-form-item :label="t(`${NS}.field.resource_code`)" required>
        <RemoteSelect v-model="form.resourceCode" :fetch="fetchResources" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.source_type`)">
        <el-select v-model="form.sourceType" style="width: 100%">
          <el-option v-for="s in ['fault', 'check', 'nonconformity', 'other']" :key="s" :label="t(`${NS}.source.${s}`)" :value="s" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.source_ref`)"><el-input v-model="form.sourceRef" :maxlength="64" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.window_from`)">
        <el-date-picker v-model="form.windowFrom" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.window_to`)">
        <el-date-picker v-model="form.windowTo" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.owner`)"><el-input v-model="form.owner" :maxlength="64" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.remark`)"><el-input v-model="form.remark" type="textarea" :rows="2" :maxlength="300" /></el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="createDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="createDialog.saving" @click="saveCreate">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="closeDialog.visible" :title="t(`${NS}.action.close`)" width="var(--bs-layout-dialog-sm)" append-to-body>
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.field.conclusion`)" required>
        <el-select v-model="closeDialog.conclusion" style="width: 100%">
          <el-option v-for="c in ['no_impact', 'remeasure', 'partial']" :key="c" :label="t(`${NS}.conclusion.${c}`)" :value="c" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.affected_reports`)">
        <el-input v-model="closeDialog.affectedReports" type="textarea" :rows="2" :placeholder="t(`${NS}.affectedPlaceholder`)" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.remark`)"><el-input v-model="closeDialog.remark" type="textarea" :rows="2" /></el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="closeDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="closeDialog.saving" @click="submitClose">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>

  <el-drawer v-model="detailDrawer.visible" :title="detailDrawer.row?.traceNo || t(`${NS}.detail`)" size="var(--bs-layout-drawer-md)">
    <div v-loading="detailDrawer.loading">
      <el-descriptions v-if="detailDrawer.row" :column="1" border size="small">
        <el-descriptions-item :label="t(`${NS}.field.resource_code`)">{{ detailDrawer.row.resourceCode }}</el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.source_type`)">{{ t(`${NS}.source.${detailDrawer.row.sourceType}`) }}</el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.source_ref`)">{{ detailDrawer.row.sourceRef || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.window`)">{{ detailDrawer.row.windowFrom }} ~ {{ detailDrawer.row.windowTo }}</el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.conclusion`)">{{ detailDrawer.row.conclusion || '-' }}</el-descriptions-item>
      </el-descriptions>
      <div class="impact-items-title">{{ t(`${NS}.items`) }}</div>
      <el-table :data="detailDrawer.items" size="small" border>
        <el-table-column prop="reportNo" :label="t(`${NS}.field.report_no`)" min-width="160" />
        <el-table-column prop="taskNo" :label="t(`${NS}.field.task_no`)" min-width="150" />
        <el-table-column prop="decision" :label="t(`${NS}.field.decision`)" width="110" />
      </el-table>
    </div>
  </el-drawer>
</template>

<style scoped>
.impact-items-title {
  margin: 14px 0 8px;
  font-weight: 600;
}
</style>
