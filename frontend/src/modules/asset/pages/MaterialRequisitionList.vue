<script setup lang="ts">
/** 物料申领单列表与详情抽屉（G-04：申领审批 → 生成出库单 → 库房确认出库闭环，库存只有一本账）。 */
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable from '@/components/list/ListTable.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useListPage } from '@/composables/useListPage'
import {
  cancelMaterialReq,
  createMaterialReq,
  createMaterialReqOutbound,
  deleteMaterialReq,
  getMaterialReq,
  listMaterialReqs,
  materialReqCounts,
  materialReqToPurchase,
  submitMaterialReq,
  updateMaterialReq,
  type MaterialReq,
  type MaterialReqItem,
} from '@/api/materialReq'
import { listItems } from '@/api/asset'
import { listTasks } from '@/api/task'
import { useWarehouseOptions } from '../composables/useAssetOptions'

defineOptions({ name: 'MaterialRequisitionList' })

interface EditItemRow {
  id?: number
  itemId: number | null
  label: string
  reqQty: number
  unit: string
  purpose: string
}

const { t } = useI18n()
const router = useRouter()
const warehouseOpts = useWarehouseOptions()

const searchModel = ref<{ q: string }>({ q: '' })
const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: 'asset.materialReq.searchPlaceholder', width: 240 },
])

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'common.action.all', count: 0 },
  { value: 'draft', labelKey: 'asset.materialReq.status.draft', count: 0 },
  { value: 'approving', labelKey: 'asset.materialReq.status.approving', count: 0 },
  { value: 'approved', labelKey: 'asset.materialReq.status.approved', count: 0 },
  { value: 'partial_issued', labelKey: 'asset.materialReq.status.partial_issued', count: 0 },
  { value: 'issued', labelKey: 'asset.materialReq.status.issued', count: 0 },
  { value: 'rejected', labelKey: 'asset.materialReq.status.rejected', count: 0 },
  { value: 'cancelled', labelKey: 'asset.materialReq.status.cancelled', count: 0 },
])

const list = useListPage<MaterialReq>({
  fetch: async (params) => {
    const data = await listMaterialReqs({
      ...params,
      q: searchModel.value.q || undefined,
    })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  defaultStatus: 'all',
  onLoaded: () => {
    void loadCounts()
  },
})

async function loadCounts() {
  await list.loadCounts(materialReqCounts, statusTabs.value)
}

onMounted(loadCounts)

const columns = [
  { prop: 'reqNo', labelKey: 'asset.materialReq.reqNo', width: 150 },
  { prop: 'status', labelKey: 'common.form.status', width: 115 },
  { prop: 'taskNo', labelKey: 'asset.materialReq.taskNo', width: 135 },
  { prop: 'applicantName', labelKey: 'asset.materialReq.applicant', width: 110 },
  { prop: 'warehouseName', labelKey: 'asset.materialReq.warehouse', width: 130 },
  { prop: 'createTime', labelKey: 'common.form.createTime', width: 165 },
]

/* ---------------- 详情抽屉 ---------------- */
const detailVisible = ref(false)
const detailLoading = ref(false)
const current = ref<MaterialReq | null>(null)
const acting = ref(false)

async function openDetail(id: number) {
  detailVisible.value = true
  detailLoading.value = true
  try {
    current.value = await getMaterialReq(id)
  } catch {
    detailVisible.value = false
  } finally {
    detailLoading.value = false
  }
}

async function runDetailAction(fn: () => Promise<unknown>, okMsg: string) {
  acting.value = true
  try {
    await fn()
    ElMessage.success(okMsg)
    if (current.value) await openDetail(current.value.id)
    list.refresh()
  } catch {
    /* http notifies */
  } finally {
    acting.value = false
  }
}

function doSubmit() {
  const cur = current.value
  if (!cur) return
  void runDetailAction(() => submitMaterialReq(cur.id), t('common.message.submitSuccess'))
}

function doCancel() {
  const cur = current.value
  if (!cur) return
  void runDetailAction(() => cancelMaterialReq(cur.id), t('common.message.saveSuccess'))
}

async function doOutbound() {
  if (!current.value) return
  acting.value = true
  try {
    const r = await createMaterialReqOutbound(current.value.id)
    ElMessage.success(t('asset.materialReq.outboundCreated', { no: r.orderNo }))
    await openDetail(current.value.id)
    list.refresh()
  } catch {
    /* http notifies */
  } finally {
    acting.value = false
  }
}

async function doToPurchase() {
  if (!current.value) return
  acting.value = true
  try {
    const r = await materialReqToPurchase(current.value.id)
    ElMessage.success(t('asset.materialReq.purchaseDraftCreated', { id: r.requestId }))
    void router.push('/procurement/requests')
  } catch {
    /* http notifies */
  } finally {
    acting.value = false
  }
}

function goStockOrders() {
  void router.push('/procurement/stock')
}

async function doDelete() {
  const cur = current.value
  if (!cur) return
  await runDetailAction(() => deleteMaterialReq(cur.id), t('common.message.deleteSuccess'))
  detailVisible.value = false
}

/* ---------------- 新建 / 编辑弹窗 ---------------- */
const editVisible = ref(false)
const editSaving = ref(false)
const editForm = reactive({
  id: null as number | null,
  taskId: null as number | null,
  warehouseId: null as number | null,
  remark: '',
  version: undefined as number | undefined,
  items: [] as EditItemRow[],
})

interface IdNameOption {
  id: number
  label: string
}
const taskOptions = ref<IdNameOption[]>([])
const materialOptions = ref<{ id: number; label: string; unit: string }[]>([])

async function searchTaskOptions(q: string) {
  try {
    const res = await listTasks({ page: 1, size: 20, q: q || undefined })
    taskOptions.value = (res.items || []).map((t) => ({
      id: t.id,
      label: `${t.taskNo || t.id} · ${t.taskName}`,
    }))
  } catch {
    taskOptions.value = []
  }
}

async function searchMaterialOptions(q: string) {
  try {
    const res = await listItems({ page: 1, size: 30, q: q || undefined })
    materialOptions.value = (res.items || []).map((it) => {
      const row = it as { id: number; name: string; code?: string; unit?: string }
      return { id: row.id, label: `${row.code || ''} ${row.name}`.trim(), unit: row.unit || '' }
    })
  } catch {
    materialOptions.value = []
  }
}

function openCreate(prefill?: { taskId?: number | null; itemId?: number; itemLabel?: string; qty?: number }) {
  editForm.id = null
  editForm.taskId = prefill?.taskId ?? null
  editForm.warehouseId = null
  editForm.remark = ''
  editForm.version = undefined
  editForm.items = prefill?.itemId
    ? [{ itemId: prefill.itemId, label: prefill.itemLabel || String(prefill.itemId), reqQty: prefill.qty || 1, unit: '', purpose: '' }]
    : [{ itemId: null, label: '', reqQty: 1, unit: '', purpose: '' }]
  void searchTaskOptions('')
  void searchMaterialOptions('')
  editVisible.value = true
}

async function openEdit(row: MaterialReq) {
  const d = await getMaterialReq(row.id)
  editForm.id = d.id
  editForm.taskId = d.taskId ?? null
  editForm.warehouseId = d.warehouseId ?? null
  editForm.remark = d.remark || ''
  editForm.version = d.version
  editForm.items = (d.items || []).map((it: MaterialReqItem) => ({
    id: it.id,
    itemId: it.itemId,
    label: `${it.itemCode || ''} ${it.itemName || ''}`.trim(),
    reqQty: it.reqQty,
    unit: it.unit || '',
    purpose: it.purpose || '',
  }))
  await Promise.all([searchTaskOptions(''), searchMaterialOptions('')])
  // 已选物料补进选项，避免 label 显示为 id
  for (const it of editForm.items) {
    if (it.itemId && !materialOptions.value.some((o) => o.id === it.itemId)) {
      materialOptions.value.push({ id: it.itemId, label: it.label, unit: it.unit })
    }
  }
  editVisible.value = true
}

function addItemRow() {
  editForm.items.push({ itemId: null, label: '', reqQty: 1, unit: '', purpose: '' })
}

function onRowMaterialChange(row: EditItemRow, val: number | string | null) {
  const id = typeof val === 'number' ? val : Number(val)
  row.itemId = Number.isFinite(id) && id > 0 ? id : null
  const opt = materialOptions.value.find((o) => o.id === row.itemId)
  if (opt) {
    row.label = opt.label
    row.unit = opt.unit
  }
}

async function saveEdit(submitAfter = false) {
  const rows = editForm.items.filter((r) => r.itemId && r.reqQty > 0)
  if (!rows.length) {
    ElMessage.warning(t('asset.materialReq.itemsRequired'))
    return
  }
  editSaving.value = true
  try {
    const payload = {
      taskId: editForm.taskId,
      warehouseId: editForm.warehouseId,
      warehouseName: warehouseOpts.opts.value.find((o) => o.value === editForm.warehouseId)?.label || '',
      remark: editForm.remark,
      version: editForm.version,
      items: rows.map((r) => ({ id: r.id, itemId: Number(r.itemId), reqQty: r.reqQty, purpose: r.purpose, unit: r.unit })),
    }
    const saved = editForm.id
      ? await updateMaterialReq(editForm.id, payload)
      : await createMaterialReq(payload)
    if (submitAfter) {
      await submitMaterialReq(saved.id)
    }
    ElMessage.success(t('common.message.saveSuccess'))
    editVisible.value = false
    list.refresh()
    if (detailVisible.value) await openDetail(saved.id)
  } catch {
    /* http notifies */
  } finally {
    editSaving.value = false
  }
}
</script>

<template>
  <ListPage :title="t('asset.materialReq.title')" :loading="list.loading.value">
    <template #actions>
      <el-button v-permission="'asset:materialReq:create'" type="primary" @click="openCreate()">
        {{ t('asset.materialReq.create') }}
      </el-button>
    </template>
    <template #searchBar>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="list.search()" @reset="list.reset()" />
    </template>
    <template #statusTabs>
      <StatusTabs :tabs="statusTabs" :model-value="String(list.query.status)" @update:model-value="list.setStatus($event)" />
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
      >
        <template #reqNo="{ row }">
          <el-button link type="primary" @click="openDetail(row.id)">{{ row.reqNo }}</el-button>
        </template>
        <template #status="{ row }">
          <StatusTag :status="String(row.status)" i18n-prefix="asset.materialReq.statusTag" />
        </template>
      </ListTable>
    </template>
  </ListPage>

  <!-- 详情抽屉 -->
  <el-drawer v-model="detailVisible" :title="current ? `${current.reqNo} · ${current.statusText}` : ''" size="var(--bs-layout-drawer-lg)">
    <div v-if="current" v-loading="detailLoading" class="req-detail">
      <el-descriptions :column="2" border>
        <el-descriptions-item :label="t('asset.materialReq.taskNo')">{{ current.taskNo || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t('asset.materialReq.warehouse')">{{ current.warehouseName || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t('asset.materialReq.applicant')">{{ current.applicantName || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t('common.form.createTime')">{{ current.createTime }}</el-descriptions-item>
      </el-descriptions>
      <el-table :data="current.items || []" border size="small">
        <el-table-column :label="t('asset.materialReq.itemName')" min-width="150">
          <template #default="{ row }">{{ row.itemCode }} {{ row.itemName }}</template>
        </el-table-column>
        <el-table-column :label="t('asset.materialReq.reqQty')" prop="reqQty" width="90" />
        <el-table-column :label="t('asset.materialReq.issuedQty')" prop="issuedQty" width="90" />
        <el-table-column :label="t('asset.materialReq.purpose')" prop="purpose" min-width="120" />
      </el-table>
      <div class="detail-footer-actions">
        <el-button
          v-if="current.status === 'draft' || current.status === 'rejected'"
          v-permission="'asset:materialReq:edit'"
          @click="openEdit(current)"
        >
          {{ t('common.action.edit') }}
        </el-button>
        <el-button
          v-if="current.status === 'draft' || current.status === 'rejected'"
          v-permission="'asset:materialReq:submit'"
          type="primary"
          :loading="acting"
          @click="doSubmit"
        >
          {{ t('common.action.submitApproval') }}
        </el-button>
        <el-button
          v-if="current.status === 'approved' || current.status === 'partial_issued'"
          v-permission="'asset:materialReq:edit'"
          type="primary"
          :loading="acting"
          @click="doOutbound"
        >
          {{ t('asset.materialReq.genOutbound') }}
        </el-button>
        <el-button v-if="current.status === 'approved' || current.status === 'partial_issued'" @click="goStockOrders">
          {{ t('asset.materialReq.goOutboundPage') }}
        </el-button>
        <el-button
          v-if="current.status === 'approved' || current.status === 'partial_issued'"
          v-permission="'procurement:request:create'"
          :loading="acting"
          @click="doToPurchase"
        >
          {{ t('asset.materialReq.toPurchase') }}
        </el-button>
        <el-button
          v-if="current.status === 'draft' || current.status === 'approved'"
          v-permission="'asset:materialReq:edit'"
          :loading="acting"
          @click="doCancel"
        >
          {{ t('asset.materialReq.cancelReq') }}
        </el-button>
        <el-button
          v-if="current.status === 'draft' || current.status === 'rejected'"
          v-permission="'asset:materialReq:delete'"
          type="danger"
          plain
          @click="doDelete"
        >
          {{ t('common.action.delete') }}
        </el-button>
      </div>
    </div>
  </el-drawer>

  <!-- 新建/编辑弹窗 -->
  <el-dialog v-model="editVisible" :title="editForm.id ? t('asset.materialReq.editTitle') : t('asset.materialReq.create')" width="var(--bs-layout-dialog-xl)" append-to-body>
    <el-form :model="editForm" label-width="100px">
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item :label="t('asset.materialReq.taskNo')">
            <el-select v-model="editForm.taskId" filterable remote clearable :remote-method="searchTaskOptions" style="width: 100%">
              <el-option v-for="o in taskOptions" :key="o.id" :label="o.label" :value="o.id" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('asset.materialReq.warehouse')">
            <el-select v-model="editForm.warehouseId" clearable style="width: 100%">
              <el-option v-for="o in warehouseOpts.opts.value" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </el-form-item>
        </el-col>
      </el-row>
      <el-form-item :label="t('asset.materialReq.itemsLabel')">
        <div class="req-item-editor">
          <div v-for="(row, idx) in editForm.items" :key="idx" class="req-item-row">
            <el-select
              :model-value="row.itemId"
              filterable
              remote
              clearable
              :remote-method="searchMaterialOptions"
              :placeholder="t('asset.materialReq.selectMaterial')"
              style="flex: 1; min-width: 200px"
              @update:model-value="(v: string | number | null) => onRowMaterialChange(row, v)"
            >
              <el-option v-for="o in materialOptions" :key="o.id" :label="o.label" :value="o.id" />
            </el-select>
            <el-input-number v-model="row.reqQty" :min="0.01" :precision="2" controls-position="right" style="width: 130px" />
            <el-input v-model="row.purpose" :placeholder="t('asset.materialReq.purpose')" style="width: 160px" />
            <el-button link type="danger" :disabled="editForm.items.length <= 1" @click="editForm.items.splice(idx, 1)">
              {{ t('common.action.delete') }}
            </el-button>
          </div>
          <el-button size="small" @click="addItemRow">{{ t('asset.materialReq.addItem') }}</el-button>
        </div>
      </el-form-item>
      <el-form-item :label="t('asset.materialReq.remark')">
        <el-input v-model="editForm.remark" type="textarea" :rows="2" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="editVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button :loading="editSaving" @click="saveEdit(false)">{{ t('common.action.saveDraft') }}</el-button>
      <el-button v-permission="'asset:materialReq:submit'" type="primary" :loading="editSaving" @click="saveEdit(true)">
        {{ t('common.action.submitApproval') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.req-detail {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-4);
}
.detail-footer-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
  padding-top: var(--bs-space-3);
  border-top: 1px solid var(--bs-color-border-default);
}
.req-item-editor {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}
.req-item-row {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
  align-items: center;
}
</style>
