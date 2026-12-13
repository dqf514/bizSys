<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import ExportButton from '@/components/list/ExportButton.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import RemoteSelect, { type RemoteOption } from '@/components/form/RemoteSelect.vue'
import PaymentCreateDialog from '../components/PaymentCreateDialog.vue'
import SettlementDetailDrawer from '../components/SettlementDetailDrawer.vue'
import { useListPage } from '@/composables/useListPage'
import { useRowBusy } from '@/composables/useRowBusy'
import { useFlowCapability } from '@/composables/useFlowCapability'
import {
  listSettlements,
  settlementCounts,
  settlementTaskOptions,
  createSettlement,
  getSettlement,
  applyInvoice,
  submitSettlement,
  adjustSettlement,
  updateInvoice,
  exportSettlements,
} from '@/api/finance'
import type { Settlement, SettlementTaskOption } from '@/api/types'

defineOptions({ name: 'SettlementList' })

const { t } = useI18n()
/** 行内异步动作防重入（双击会产生两条重复的审批实例） */
const busy = useRowBusy()
/** F5：结算审批流程总开关（关闭时隐藏「提交审批」，否则点下去撞 70006） */
const { flowEnabled } = useFlowCapability()

const searchModel = ref<Record<string, any>>({ q: '' })
const searchFields: SearchField[] = [
  { key: 'q', labelKey: 'finance.settlement.searchQ', placeholderKey: 'finance.settlement.placeholderQ', width: 260 },
]

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'common.action.all', count: 0 },
  { value: 'approving', labelKey: 'finance.settlement.status.approving', count: 0 },
  { value: 'pending', labelKey: 'finance.settlement.status.pending', count: 0 },
  { value: 'invoicing', labelKey: 'finance.settlement.status.invoicing', count: 0 },
  { value: 'invoiced', labelKey: 'finance.settlement.status.invoiced', count: 0 },
  { value: 'paid', labelKey: 'finance.settlement.status.paid', count: 0 },
  { value: 'rejected', labelKey: 'finance.settlement.status.rejected', count: 0 },
])

const counts = ref<Record<string, number>>({})

async function loadCounts() {
  // 「全部」以后端下发的 `all` 为准（见 useListPage::loadCounts）
  counts.value = await list.loadCounts(settlementCounts, statusTabs.value)
}

onMounted(() => void loadCounts())

const list = useListPage<Settlement>({
  fetch: async (params) => {
    const data = await listSettlements({
      ...params,
      q: searchModel.value.q || undefined,
    })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  exportFn: (params) =>
    exportSettlements({
      ...params,
      q: searchModel.value.q || undefined,
    }),
  defaultStatus: 'all',
  onLoaded: () => {
    void loadCounts()
  },
})

function fmtAmount(row: Settlement, prop: string) {
  const raw = (row as unknown as Record<string, unknown>)[prop]
  const n = Number(raw ?? 0)
  return Number.isFinite(n) ? n.toLocaleString() : String(raw ?? '-')
}

const columns: ListColumn[] = [
  { prop: 'settlementNo', labelKey: 'finance.settlement.settlementNo', width: 150, fixed: 'left', sortable: 'settlement_no' },
  { prop: 'taskNo', labelKey: 'finance.settlement.taskNo', width: 140, sortable: 'task_no' },
  { prop: 'customerName', labelKey: 'finance.settlement.customerName', minWidth: 140, sortable: 'customer_name' },
  { prop: 'contractNo', labelKey: 'finance.settlement.contractNo', width: 140, sortable: 'contract_no' },
  { prop: 'amount', labelKey: 'finance.settlement.amount', width: 120, align: 'right', sortable: 'amount' },
  { prop: 'invoiceableAmount', labelKey: 'finance.settlement.invoiceableAmount', width: 120, align: 'right', sortable: 'invoiceable_amount' },
  { prop: 'status', labelKey: 'common.form.status', width: 110, sortable: 'status' },
  { prop: 'confirmStatus', labelKey: 'finance.settlement.confirmStatusLabel', width: 100, sortable: 'confirm_status' },
  { prop: 'createBy', labelKey: 'finance.settlement.createBy', width: 100 },
  { prop: 'createTime', labelKey: 'finance.settlement.createTime', width: 160, sortable: 'create_time' },
]

/** 行内动作随状态/确认态变化 */
function rowActions(row: Settlement): ActionItem[] {
  const acts: ActionItem[] = [{ key: 'detail', tip: 'common.action.detail' }]
  if (row.status === 'rejected' && flowEnabled('settlement')) {
    acts.push({
      key: 'submit',
      tip: 'finance.settlement.resubmit',
      perm: 'finance:settlement:create',
      loading: busy.isBusy(row.id),
    })
  }
  // 0.28.0：金额调整只在「待开票 / 已驳回」可用（开票审批中及以后金额锁定）
  if (row.status === 'pending' || row.status === 'rejected') {
    acts.push({
      key: 'adjust',
      tip: 'finance.settlement.adjust',
      icon: 'EditPen',
      perm: 'finance:settlement:adjust',
    })
  }
  if (row.status === 'pending' && row.confirmStatus !== 'confirmed') {
    acts.push({ key: 'sendConfirm', tip: 'finance.settlement.sendConfirm', icon: 'Position', perm: 'finance:settlement:confirm' })
  }
  if (row.status === 'pending' && row.confirmStatus === 'confirmed') {
    acts.push({ key: 'invoice', tip: 'finance.settlement.applyInvoice', perm: 'finance:invoice:apply' })
  }
  if (row.status === 'invoiced') {
    acts.push({ key: 'registerInvoice', tip: 'finance.settlement.registerInvoice', icon: 'Postcard', perm: 'finance:invoice:edit' })
    acts.push({ key: 'registerPayment', tip: 'finance.settlement.registerPayment', icon: 'CreditCard', perm: 'finance:payment:create' })
  }
  return acts
}

function onRowAction(key: string, row: Settlement) {
  if (key === 'detail') openDetail(row)
  else if (key === 'submit') void doResubmit(row)
  else if (key === 'adjust') openAdjust(row)
  else if (key === 'sendConfirm') openDetail(row)
  else if (key === 'invoice') void doApplyInvoice(row)
  else if (key === 'registerInvoice') void openInvoiceRegister(row)
  else if (key === 'registerPayment') openPaymentRegister(row)
}

/* ---------- create settlement dialog ---------- */const createVisible = ref(false)
const createFormRef = ref<FormInstance>()
const createSaving = ref(false)
const createForm = reactive({
  taskId: null as number | null,
  amount: undefined as number | undefined,
  invoiceableAmount: undefined as number | undefined,
  adjustReason: '',
  remark: '',
})
let invoiceableDirty = false

watch(
  () => createForm.amount,
  (v) => {
    if (!invoiceableDirty) createForm.invoiceableAmount = v
  },
)

/** 0.28.0：最近一次任务下拉的建议金额（按合同可开票余额） */
const taskOptions = ref<SettlementTaskOption[]>([])
const suggestedAmount = computed(() => {
  const opt = taskOptions.value.find((o) => o.value === createForm.taskId)
  const n = Number(opt?.suggestedAmount ?? 0)
  return Number.isFinite(n) ? n : 0
})

async function fetchTaskOptions(q: string): Promise<RemoteOption[]> {
  try {
    const options = await settlementTaskOptions(q)
    taskOptions.value = options ?? []
    return taskOptions.value.map((x) => ({ id: x.value, label: x.label, sub: x.sub }))
  } catch {
    return []
  }
}

function openCreate() {
  invoiceableDirty = false
  taskOptions.value = []
  Object.assign(createForm, {
    taskId: null,
    amount: undefined,
    invoiceableAmount: undefined,
    adjustReason: '',
    remark: '',
  })
  createVisible.value = true
}

async function saveCreate() {
  if (!createFormRef.value) return
  const ok = await createFormRef.value.validate().catch(() => false)
  if (!ok) return
  if (!createForm.taskId) return
  createSaving.value = true
  try {
    await createSettlement({
      taskId: createForm.taskId,
      // 0.28.0：留空 = 按合同可开票余额推导（后端 80004 兜底）
      amount: createForm.amount === undefined || createForm.amount === null ? undefined : Number(createForm.amount),
      invoiceableAmount:
        createForm.invoiceableAmount === undefined ? undefined : Number(createForm.invoiceableAmount),
      adjustReason: createForm.adjustReason || undefined,
      remark: createForm.remark || undefined,
    })
    ElMessage.success(t('common.message.createSuccess'))
    createVisible.value = false
    list.refresh()
  } catch {
    /* http notifies */
  } finally {
    createSaving.value = false
  }
}

/* ---------- adjust amount dialog (0.28.0) ---------- */
const adjustVisible = ref(false)
const adjustFormRef = ref<FormInstance>()
const adjustSaving = ref(false)
const adjustForm = reactive({
  id: null as number | null,
  settlementNo: '',
  mode: 'amount' as 'amount' | 'delta',
  amount: undefined as number | undefined,
  delta: undefined as number | undefined,
  reason: '',
})

function openAdjust(row: Settlement) {
  Object.assign(adjustForm, {
    id: row.id,
    settlementNo: row.settlementNo,
    mode: 'amount',
    amount: row.amount === null || row.amount === undefined ? undefined : Number(row.amount),
    delta: undefined,
    reason: '',
  })
  adjustVisible.value = true
}

async function saveAdjust() {
  if (!adjustFormRef.value || !adjustForm.id) return
  const ok = await adjustFormRef.value.validate().catch(() => false)
  if (!ok) return
  adjustSaving.value = true
  try {
    await adjustSettlement(adjustForm.id, {
      amount: adjustForm.mode === 'amount' ? Number(adjustForm.amount) : undefined,
      delta: adjustForm.mode === 'delta' ? Number(adjustForm.delta) : undefined,
      reason: adjustForm.reason,
    })
    ElMessage.success(t('common.message.updateSuccess'))
    adjustVisible.value = false
    list.refresh()
    if (detailVisible.value) drawerRef.value?.reload()
  } catch {
    /* http notifies */
  } finally {
    adjustSaving.value = false
  }
}

/* ---------- detail drawer (shared component) ---------- */
const detailVisible = ref(false)
const detailId = ref<number | null>(null)
const drawerRef = ref<InstanceType<typeof SettlementDetailDrawer>>()

function openDetail(row: Settlement) {
  detailId.value = row.id
  detailVisible.value = true
}

/* ---------- apply invoice ---------- */
async function doApplyInvoice(row: Settlement) {
  try {
    await ElMessageBox.confirm(t('finance.settlement.applyInvoiceConfirm'), t('common.action.confirm'), {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await applyInvoice(row.id)
    ElMessage.success(t('common.message.submitSuccess'))
    list.refresh()
  } catch {
    /* http notifies */
  }
}

/* ---------- resubmit rejected settlement ---------- */
async function doResubmit(row: Settlement) {
  try {
    await ElMessageBox.confirm(t('finance.settlement.resubmitConfirm'), t('common.action.confirm'), {
      type: 'warning',
    })
  } catch {
    return
  }
  // 防重入：双击会产生两条重复的审批实例
  await busy.run(row.id, async () => {
    try {
      await submitSettlement(row.id)
      ElMessage.success(t('common.message.submitSuccess'))
      list.refresh()
    } catch {
      /* http notifies */
    }
  })
}

/* ---------- register invoice dialog ---------- */
const invoiceVisible = ref(false)
const invoiceFormRef = ref<FormInstance>()
const invoiceSaving = ref(false)
const invoiceForm = reactive({
  invoiceId: null as number | null,
  invoiceNo: '',
  amount: undefined as number | undefined,
  invoiceDate: '',
})

async function openInvoiceRegister(row: Settlement) {
  try {
    const d = await getSettlement(row.id)
    const invoices = d.invoices ?? []
    const inv = invoices.find((i) => !i.invoiceNo) ?? invoices[invoices.length - 1]
    if (!inv) {
      ElMessage.warning(t('finance.settlement.noInvoice'))
      return
    }
    Object.assign(invoiceForm, {
      invoiceId: inv.id,
      invoiceNo: inv.invoiceNo ?? '',
      amount: inv.amount === undefined || inv.amount === null ? undefined : Number(inv.amount),
      invoiceDate: inv.invoiceDate ?? '',
    })
    invoiceVisible.value = true
  } catch {
    /* http notifies */
  }
}

async function saveInvoice() {
  if (!invoiceFormRef.value || !invoiceForm.invoiceId) return
  const ok = await invoiceFormRef.value.validate().catch(() => false)
  if (!ok) return
  invoiceSaving.value = true
  try {
    await updateInvoice(invoiceForm.invoiceId, {
      invoiceNo: invoiceForm.invoiceNo,
      amount: Number(invoiceForm.amount),
      invoiceDate: invoiceForm.invoiceDate || undefined,
    })
    ElMessage.success(t('common.message.updateSuccess'))
    invoiceVisible.value = false
    list.refresh()
    if (detailVisible.value) drawerRef.value?.reload()
  } catch {
    /* http notifies */
  } finally {
    invoiceSaving.value = false
  }
}

/* ---------- payment registration (shared dialog) ---------- */
const paymentVisible = ref(false)
const paymentPreset = ref<Settlement | null>(null)

function openPaymentRegister(row: Settlement) {
  paymentPreset.value = row
  paymentVisible.value = true
}
</script>

<template>
  <ListPage :title="t('finance.settlement.title')" :loading="list.loading.value">
    <template #actions>
      <el-button v-permission="'finance:settlement:create'" type="primary" @click="openCreate">
        {{ t('finance.settlement.create') }}
      </el-button>
      <ExportButton v-permission="'finance:settlement:export'" :export-fn="() => list.exportList()" />
    </template>

    <template #searchBar>
      <SearchBar
        v-model="searchModel"
        :fields="searchFields"
        @search="list.search()"
        @reset="searchModel = { q: '' }; list.reset()"
      />
    </template>

    <template #statusTabs>
      <StatusTabs
        :tabs="statusTabs"
        :model-value="String(list.query.status)"
        @update:model-value="list.setStatus($event)"
      />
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
        @sort-change="list.onSortChange"
      >
        <template #settlementNo="{ row }">
          <el-button link type="primary" @click="openDetail(row)">
            {{ row.settlementNo }}
          </el-button>
        </template>
        <template #amount="{ row }">{{ fmtAmount(row, 'amount') }}</template>
        <template #invoiceableAmount="{ row }">{{ fmtAmount(row, 'invoiceableAmount') }}</template>
        <template #status="{ row }">
          <StatusTag :status="String(row.status)" i18n-prefix="finance.settlement.status" />
        </template>
        <template #confirmStatus="{ row }">
          <StatusTag
            v-if="row.confirmStatus"
            :status="String(row.confirmStatus)"
            i18n-prefix="finance.settlement.confirmStatus"
          />
          <span v-else>-</span>
        </template>
        <template #extraColumns>
          <el-table-column :label="t('common.action.operate')" width="130" fixed="right" align="center" header-align="center">
            <template #default="{ row }">
              <ActionBar :actions="rowActions(row)" @select="(k) => onRowAction(k, row)" />
            </template>
          </el-table-column>
        </template>
      </ListTable>
    </template>
  </ListPage>

  <el-dialog v-model="createVisible" :title="t('finance.settlement.create')" width="var(--bs-layout-dialog-md)" append-to-body>
    <el-alert type="info" :closable="false" :title="t('finance.settlement.submitTip')" class="create-tip" />
    <el-form ref="createFormRef" :model="createForm" label-width="110px">
      <el-form-item
        :label="t('finance.settlement.selectTask')"
        prop="taskId"
        :rules="[{ required: true, message: t('common.form.required') }]"
      >
        <RemoteSelect v-model="createForm.taskId" :fetch="fetchTaskOptions" />
      </el-form-item>
      <el-form-item :label="t('finance.settlement.amount')" prop="amount">
        <el-input-number v-model="createForm.amount" :min="0" :precision="2" style="width: 100%" />
        <div class="field-hint">
          {{
            suggestedAmount > 0
              ? t('finance.settlement.suggestedAmount', { amount: suggestedAmount.toLocaleString() })
              : t('finance.settlement.suggestedAmountNone')
          }}
        </div>
      </el-form-item>
      <el-form-item :label="t('finance.settlement.adjustReason')">
        <el-input
          v-model="createForm.adjustReason"
          :placeholder="t('finance.settlement.adjustReasonPlaceholder')"
          maxlength="500"
        />
      </el-form-item>
      <el-form-item :label="t('finance.settlement.invoiceableAmount')">
        <el-input-number
          v-model="createForm.invoiceableAmount"
          :min="0"
          :precision="2"
          style="width: 100%"
          @change="invoiceableDirty = true"
        />
      </el-form-item>
      <el-form-item :label="t('finance.settlement.remark')">
        <el-input v-model="createForm.remark" type="textarea" :rows="2" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="createVisible = false">{{ t('common.action.cancel') }}</el-button>
      <!-- 结算单后端没有草稿态，只能「提交审批」；流程总开关关闭时后端会 70006 拒绝，直接隐藏 -->
      <el-button v-if="flowEnabled('settlement')" type="primary" :loading="createSaving" @click="saveCreate">
        {{ t('common.action.submitApproval') }}
      </el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="invoiceVisible" :title="t('finance.settlement.registerInvoice')" width="var(--bs-layout-dialog-sm)" append-to-body>
    <el-form ref="invoiceFormRef" :model="invoiceForm" label-width="110px">
      <el-form-item
        :label="t('finance.settlement.invoiceNo')"
        prop="invoiceNo"
        :rules="[{ required: true, message: t('common.form.required') }]"
      >
        <el-input v-model="invoiceForm.invoiceNo" />
      </el-form-item>
      <el-form-item
        :label="t('finance.settlement.amount')"
        prop="amount"
        :rules="[{ required: true, type: 'number', message: t('common.form.required') }]"
      >
        <el-input-number v-model="invoiceForm.amount" :min="0" :precision="2" style="width: 100%" />
      </el-form-item>
      <el-form-item :label="t('finance.settlement.invoiceDate')">
        <el-date-picker v-model="invoiceForm.invoiceDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="invoiceVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="invoiceSaving" @click="saveInvoice">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog
    v-model="adjustVisible"
    :title="t('finance.settlement.adjustTitle')"
    width="var(--bs-layout-dialog-sm)"
    append-to-body
  >
    <el-form ref="adjustFormRef" :model="adjustForm" label-width="110px">
      <el-form-item :label="t('finance.settlement.settlementNo')">
        <span>{{ adjustForm.settlementNo }}</span>
      </el-form-item>
      <el-form-item :label="t('finance.settlement.adjustMode')">
        <el-radio-group v-model="adjustForm.mode">
          <el-radio value="amount">{{ t('finance.settlement.adjustModeAmount') }}</el-radio>
          <el-radio value="delta">{{ t('finance.settlement.adjustModeDelta') }}</el-radio>
        </el-radio-group>
      </el-form-item>
      <el-form-item
        v-if="adjustForm.mode === 'amount'"
        :label="t('finance.settlement.amount')"
        prop="amount"
        :rules="[{ required: true, type: 'number', message: t('common.form.required') }]"
      >
        <el-input-number v-model="adjustForm.amount" :min="0" :precision="2" style="width: 100%" />
      </el-form-item>
      <el-form-item
        v-else
        :label="t('finance.settlement.adjustDelta')"
        prop="delta"
        :rules="[{ required: true, type: 'number', message: t('common.form.required') }]"
      >
        <el-input-number v-model="adjustForm.delta" :precision="2" style="width: 100%" />
      </el-form-item>
      <el-form-item
        :label="t('finance.settlement.adjustReason')"
        prop="reason"
        :rules="[{ required: true, message: t('common.form.required') }]"
      >
        <el-input v-model="adjustForm.reason" type="textarea" :rows="2" maxlength="500" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="adjustVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="adjustSaving" @click="saveAdjust">
        {{ t('common.action.save') }}
      </el-button>
    </template>
  </el-dialog>

  <PaymentCreateDialog v-model="paymentVisible" :preset="paymentPreset" @saved="list.refresh()" />

  <SettlementDetailDrawer ref="drawerRef" v-model="detailVisible" :settlement-id="detailId" @changed="list.refresh()" />
</template>

<style scoped>
.create-tip {
  margin-bottom: var(--bs-space-3);
}
.field-hint {
  margin-top: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-text-secondary);
}
</style>
