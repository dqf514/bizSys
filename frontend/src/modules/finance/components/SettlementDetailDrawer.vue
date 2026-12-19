<script setup lang="ts">
/**
 * 结算单详情抽屉。
 *
 * 0.76.0 列表查看统一：相关内容按 Tab 陈列 ——
 * 基本信息（含客户确认操作与记录）/ 金额调整留痕 / 发票记录 / 到账记录 / 签批时间线。
 * 数据由 `GET /finance/settlements/{id}` 一次下发（SettlementDetail），无需按 Tab 懒加载；
 * 「金额调整留痕」无记录时不渲染该 Tab（与重构前的条件区块行为一致）。
 */
import { reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import StatusTag from '@/components/common/StatusTag.vue'
import ApprovalTimeline from '@/components/approval/ApprovalTimeline.vue'
import RemoteSelect, { type RemoteOption } from '@/components/form/RemoteSelect.vue'
import { useDictOptions } from '@/composables/useDict'
import { getSettlement, sendSettlementConfirm, confirmSettlement } from '@/api/finance'
import { userOptions } from '@/api/admin'
import type { SettlementDetail } from '@/api/types'

defineOptions({ name: 'SettlementDetailDrawer' })

const props = defineProps<{
  modelValue: boolean
  settlementId: number | null
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (e: 'changed'): void
}>()

const { t } = useI18n()

const loading = ref(false)
const detail = ref<SettlementDetail | null>(null)
const activeTab = ref('basic')

const payTypeOpts = useDictOptions('pay_type')

function payTypeLabel(value: unknown) {
  const v = String(value ?? '')
  return payTypeOpts.opts.value.find((x) => x.value === v)?.label || v || '-'
}

function fmtAmount(row: Record<string, unknown>, prop: string) {
  const n = Number(row[prop] ?? 0)
  return Number.isFinite(n) ? n.toLocaleString() : String(row[prop] ?? '-')
}

async function load() {
  if (!props.settlementId) return
  loading.value = true
  try {
    detail.value = await getSettlement(props.settlementId)
  } catch {
    detail.value = null
  } finally {
    loading.value = false
  }
}

watch(
  () => [props.modelValue, props.settlementId],
  ([visible]) => {
    if (visible) {
      detail.value = null
      activeTab.value = 'basic'
      void load()
    }
  },
)

defineExpose({ reload: load })

/* ---------- 客户确认 ---------- */
async function fetchUsers(q: string): Promise<RemoteOption[]> {
  try {
    const data = await userOptions(q)
    return (data ?? []).map((u) => ({ id: u.id, label: u.label, sub: u.sub }))
  } catch {
    return []
  }
}

const sendVisible = ref(false)
const sendSaving = ref(false)
const sendForm = reactive({ receiverId: null as number | null, note: '' })

function openSend() {
  Object.assign(sendForm, { receiverId: null, note: '' })
  sendVisible.value = true
}

async function doSend() {
  if (!props.settlementId || !sendForm.receiverId) return
  sendSaving.value = true
  try {
    await sendSettlementConfirm(props.settlementId, {
      receiverId: sendForm.receiverId,
      note: sendForm.note || undefined,
    })
    ElMessage.success(t('common.message.submitSuccess'))
    sendVisible.value = false
    await load()
    emit('changed')
  } catch {
    /* http notifies */
  } finally {
    sendSaving.value = false
  }
}

const markVisible = ref(false)
const markSaving = ref(false)
const markForm = reactive({ action: 'confirm' as 'confirm' | 'object', note: '' })

function openMark(action: 'confirm' | 'object') {
  Object.assign(markForm, { action, note: '' })
  markVisible.value = true
}

async function doMark() {
  if (!props.settlementId) return
  markSaving.value = true
  try {
    await confirmSettlement(props.settlementId, { action: markForm.action, note: markForm.note })
    ElMessage.success(t('common.message.submitSuccess'))
    markVisible.value = false
    await load()
    emit('changed')
  } catch {
    /* http notifies */
  } finally {
    markSaving.value = false
  }
}
</script>

<template>
  <el-drawer
    :model-value="props.modelValue"
    :title="t('finance.settlement.detail')"
    size="var(--bs-layout-drawer-md)"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-loading="loading" class="drawer-body">
      <template v-if="detail">
        <el-tabs v-model="activeTab">
          <el-tab-pane name="basic">
            <template #label>{{ t('finance.detail.basicInfo') }}</template>
            <el-descriptions :column="2" border>
              <el-descriptions-item :label="t('finance.settlement.settlementNo')">{{ detail.settlementNo }}</el-descriptions-item>
              <el-descriptions-item :label="t('finance.settlement.taskNo')">{{ detail.taskNo }}</el-descriptions-item>
              <el-descriptions-item :label="t('finance.settlement.customerName')">{{ detail.customerName }}</el-descriptions-item>
              <el-descriptions-item :label="t('finance.settlement.contractNo')">{{ detail.contractNo || '-' }}</el-descriptions-item>
              <el-descriptions-item :label="t('finance.settlement.amount')">
                {{ fmtAmount(detail as unknown as Record<string, unknown>, 'amount') }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('finance.settlement.invoiceableAmount')">
                {{ fmtAmount(detail as unknown as Record<string, unknown>, 'invoiceableAmount') }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('finance.settlement.baseAmount')">
                {{ fmtAmount(detail as unknown as Record<string, unknown>, 'baseAmount') }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('finance.settlement.adjustAmount')">
                {{ fmtAmount(detail as unknown as Record<string, unknown>, 'adjustAmount') }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('finance.settlement.contractBalance')">
                {{ fmtAmount(detail as unknown as Record<string, unknown>, 'contractBalance') }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('common.form.status')">
                <StatusTag :status="detail.status" i18n-prefix="finance.settlement.status" />
              </el-descriptions-item>
              <el-descriptions-item :label="t('finance.settlement.confirmStatusLabel')">
                <StatusTag
                  v-if="detail.confirmStatus"
                  :status="detail.confirmStatus"
                  i18n-prefix="finance.settlement.confirmStatus"
                />
                <span v-else>{{ t('finance.settlement.notConfirmed') }}</span>
              </el-descriptions-item>
              <el-descriptions-item :label="t('finance.settlement.createBy')">{{ detail.createBy || '-' }}</el-descriptions-item>
              <el-descriptions-item :label="t('finance.settlement.createTime')">{{ detail.createTime || '-' }}</el-descriptions-item>
              <el-descriptions-item :label="t('finance.settlement.remark')">{{ detail.remark || '-' }}</el-descriptions-item>
            </el-descriptions>

            <!-- 客户确认操作（仅待开票状态）+ 确认记录 -->
            <template v-if="detail.status === 'pending'">
              <el-alert type="info" :closable="false" :title="t('finance.settlement.confirmHint')" class="confirm-hint" />
              <div v-permission="'finance:settlement:confirm'" class="confirm-actions">
                <el-button
                  v-if="!detail.confirmStatus || detail.confirmStatus === 'objected'"
                  type="primary"
                  @click="openSend"
                >
                  {{ t('finance.settlement.sendConfirm') }}
                </el-button>
                <template v-if="detail.confirmStatus === 'pending'">
                  <el-button type="success" @click="openMark('confirm')">{{ t('finance.settlement.markConfirmed') }}</el-button>
                  <el-button type="danger" plain @click="openMark('object')">{{ t('finance.settlement.markObjected') }}</el-button>
                </template>
              </div>
            </template>

            <template v-if="detail.confirmRecords?.length">
              <div class="confirm-records-title">{{ t('finance.settlement.confirmRecords') }}</div>
              <el-table :data="detail.confirmRecords" border size="small">
                <el-table-column prop="action" :label="t('common.form.status')" width="100" sortable>
                  <template #default="{ row }">
                    <StatusTag :status="row.action" i18n-prefix="finance.settlement.confirmAction" />
                  </template>
                </el-table-column>
                <el-table-column prop="operatorName" :label="t('finance.settlement.confirmOperator')" width="100" sortable />
                <el-table-column prop="receiverName" :label="t('finance.settlement.confirmReceiver')" width="100" sortable>
                  <template #default="{ row }">{{ row.receiverName || '-' }}</template>
                </el-table-column>
                <el-table-column prop="note" :label="t('finance.settlement.confirmNote')" min-width="140">
                  <template #default="{ row }">{{ row.note || '-' }}</template>
                </el-table-column>
                <el-table-column prop="createTime" :label="t('finance.settlement.createTime')" width="160" sortable />
              </el-table>
            </template>
          </el-tab-pane>

          <el-tab-pane v-if="detail.adjustRecords?.length" name="adjust">
            <template #label>
              {{ t('finance.settlement.adjustRecords') }}
              <span class="bs-tab-count">({{ detail.adjustRecords.length }})</span>
            </template>
            <el-table :data="detail.adjustRecords" border size="small">
              <el-table-column prop="action" :label="t('common.form.status')" width="100">
                <template #default="{ row }">
                  <StatusTag :status="row.action" i18n-prefix="finance.settlement.adjustAction" />
                </template>
              </el-table-column>
              <el-table-column prop="beforeAmount" :label="t('finance.settlement.adjustBefore')" width="110" align="right">
                <template #default="{ row }">{{ fmtAmount(row, 'beforeAmount') }}</template>
              </el-table-column>
              <el-table-column prop="afterAmount" :label="t('finance.settlement.adjustAfter')" width="110" align="right">
                <template #default="{ row }">{{ fmtAmount(row, 'afterAmount') }}</template>
              </el-table-column>
              <el-table-column prop="delta" :label="t('finance.settlement.adjustDelta')" width="110" align="right">
                <template #default="{ row }">{{ fmtAmount(row, 'delta') }}</template>
              </el-table-column>
              <el-table-column prop="reason" :label="t('finance.settlement.adjustReason')" min-width="160">
                <template #default="{ row }">{{ row.reason || '-' }}</template>
              </el-table-column>
              <el-table-column prop="operatorName" :label="t('finance.settlement.adjustOperator')" width="100">
                <template #default="{ row }">{{ row.operatorName || '-' }}</template>
              </el-table-column>
              <el-table-column prop="createTime" :label="t('finance.settlement.createTime')" width="160" />
            </el-table>
          </el-tab-pane>

          <el-tab-pane name="invoices">
            <template #label>
              {{ t('finance.settlement.invoices') }}
              <span v-if="detail.invoices?.length" class="bs-tab-count">({{ detail.invoices.length }})</span>
            </template>
            <el-table :data="detail.invoices ?? []" border size="small">
              <el-table-column prop="invoiceNo" :label="t('finance.settlement.invoiceNo')" min-width="140" sortable>
                <template #default="{ row }">{{ row.invoiceNo || '-' }}</template>
              </el-table-column>
              <el-table-column prop="amount" :label="t('finance.settlement.amount')" width="120" sortable align="right">
                <template #default="{ row }">{{ fmtAmount(row, 'amount') }}</template>
              </el-table-column>
              <el-table-column prop="invoiceDate" :label="t('finance.settlement.invoiceDate')" width="120" sortable>
                <template #default="{ row }">{{ row.invoiceDate || '-' }}</template>
              </el-table-column>
              <el-table-column prop="status" :label="t('finance.settlement.invoiceStatus')" width="110" sortable>
                <template #default="{ row }">{{ row.status || '-' }}</template>
              </el-table-column>
            </el-table>
          </el-tab-pane>

          <el-tab-pane name="payments">
            <template #label>
              {{ t('finance.settlement.payments') }}
              <span v-if="detail.payments?.length" class="bs-tab-count">({{ detail.payments.length }})</span>
            </template>
            <el-table :data="detail.payments ?? []" border size="small">
              <el-table-column prop="paymentNo" :label="t('finance.payment.paymentNo')" min-width="140" sortable />
              <el-table-column prop="payType" :label="t('finance.payment.payType')" width="110" sortable>
                <template #default="{ row }">{{ payTypeLabel(row.payType) }}</template>
              </el-table-column>
              <el-table-column prop="payerName" :label="t('finance.payment.payerName')" min-width="120" sortable />
              <el-table-column prop="amount" :label="t('finance.payment.amount')" width="120" sortable align="right">
                <template #default="{ row }">{{ fmtAmount(row, 'amount') }}</template>
              </el-table-column>
              <el-table-column prop="bank" :label="t('finance.payment.bank')" min-width="120">
                <template #default="{ row }">{{ row.bank || '-' }}</template>
              </el-table-column>
              <el-table-column prop="paidAt" :label="t('finance.payment.paidAt')" width="110" sortable />
            </el-table>
          </el-tab-pane>

          <el-tab-pane name="timeline">
            <template #label>
              {{ t('finance.settlement.invoiceTimeline') }}
              <span v-if="detail.timeline?.length" class="bs-tab-count">({{ detail.timeline.length }})</span>
            </template>
            <ApprovalTimeline :records="detail.timeline ?? []" />
          </el-tab-pane>
        </el-tabs>
      </template>
    </div>

    <el-dialog v-model="sendVisible" :title="t('finance.settlement.sendConfirm')" width="var(--bs-layout-dialog-sm)" append-to-body>
      <el-form label-width="90px">
        <el-form-item :label="t('finance.settlement.confirmReceiver')" required>
          <RemoteSelect v-model="sendForm.receiverId" :fetch="fetchUsers" />
        </el-form-item>
        <el-form-item :label="t('finance.settlement.confirmNote')">
          <el-input v-model="sendForm.note" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="sendVisible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :disabled="!sendForm.receiverId" :loading="sendSaving" @click="doSend">
          {{ t('common.action.submit') }}
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="markVisible"
      :title="markForm.action === 'confirm' ? t('finance.settlement.markConfirmed') : t('finance.settlement.markObjected')"
      width="var(--bs-layout-dialog-sm)"
      append-to-body
    >
      <el-form label-width="90px">
        <el-form-item :label="t('finance.settlement.confirmNote')">
          <el-input
            v-model="markForm.note"
            type="textarea"
            :rows="2"
            :placeholder="t('finance.settlement.confirmNotePlaceholder')"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="markVisible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="markSaving" @click="doMark">{{ t('common.action.submit') }}</el-button>
      </template>
    </el-dialog>
  </el-drawer>
</template>

<style scoped>
.drawer-body {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.confirm-hint {
  margin-top: var(--bs-space-3);
}

.confirm-actions {
  display: flex;
  gap: var(--bs-space-2);
  margin-top: var(--bs-space-2);
}

.confirm-records-title {
  margin-top: var(--bs-space-3);
  font-weight: 600;
  color: var(--bs-color-fg-default);
}
</style>
