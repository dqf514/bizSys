<script setup lang="ts">
/**
 * 到账详情抽屉（0.75.0 列表查看统一）：列表首列点击 = 查看。
 *
 * 两个 Tab：基本信息 + 关联结算单（结算 Tab 内可直接打开结算单详情抽屉）。
 * 查看权限 = 列表权限（后端 `GET /finance/payments/{id}` 同口径）；
 * 结算单被软删时 `settlement` 为 null —— 到账记录本身仍可见。
 */
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import StatusTag from '@/components/common/StatusTag.vue'
import SettlementDetailDrawer from './SettlementDetailDrawer.vue'
import { useDictOptions } from '@/composables/useDict'
import { getPayment } from '@/api/finance'
import type { PaymentDetail } from '@/api/types'

defineOptions({ name: 'PaymentDetailDrawer' })

const props = defineProps<{
  modelValue: boolean
  paymentId: number | null
}>()

const emit = defineEmits<{ (e: 'update:modelValue', v: boolean): void }>()

const { t } = useI18n()
const payTypeOpts = useDictOptions('pay_type')

const loading = ref(false)
const detail = ref<PaymentDetail | null>(null)
const activeTab = ref('basic')
const settleVisible = ref(false)
const settleId = ref<number | null>(null)

async function load() {
  if (!props.paymentId) return
  loading.value = true
  try {
    detail.value = await getPayment(props.paymentId)
  } catch {
    detail.value = null
  } finally {
    loading.value = false
  }
}

watch(
  () => [props.modelValue, props.paymentId],
  ([visible]) => {
    if (!visible) return
    detail.value = null
    activeTab.value = 'basic'
    void load()
  },
)

function openSettlement() {
  const sid = detail.value?.settlement?.id
  if (!sid) return
  settleId.value = sid
  settleVisible.value = true
}

function payTypeLabel(v: string): string {
  return payTypeOpts.opts.value.find((o) => o.value === v)?.label || v || '-'
}

function fmtMoney(v: number | null | undefined): string {
  const n = Number(v ?? 0)
  return Number.isFinite(n) ? n.toLocaleString() : String(v ?? '-')
}
</script>

<template>
  <el-drawer
    :model-value="props.modelValue"
    size="var(--bs-layout-drawer-md)"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <template #header>
      <div class="drawer-header">
        <span class="drawer-title">{{ detail?.paymentNo || t('finance.payment.detail') }}</span>
        <StatusTag v-if="detail" :status="String(detail.status)" i18n-prefix="finance.payment.status" />
      </div>
    </template>

    <div v-loading="loading" class="drawer-body">
      <template v-if="detail">
        <el-tabs v-model="activeTab">
          <el-tab-pane name="basic">
            <template #label>{{ t('finance.detail.basicInfo') }}</template>
            <el-descriptions :column="1" border size="small">
              <el-descriptions-item :label="t('finance.payment.paymentNo')">
                {{ detail.paymentNo || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('finance.payment.payType')">
                {{ payTypeLabel(detail.payType) }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('finance.payment.payerName')">
                {{ detail.payerName || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('finance.payment.payerAccount')">
                {{ detail.payerAccount || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('finance.payment.amount')">
                {{ fmtMoney(detail.amount) }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('finance.payment.bank')">
                {{ detail.bank || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('finance.payment.paidAt')">
                {{ detail.paidAt || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('finance.settlement.customerName')">
                {{ detail.customerName || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('finance.settlement.taskNo')">
                {{ detail.taskNo || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('finance.payment.remark')">
                {{ detail.remark || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('finance.payment.createBy')">
                {{ detail.createBy || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('finance.payment.createTime')">
                {{ detail.createTime || '-' }}
              </el-descriptions-item>
            </el-descriptions>
          </el-tab-pane>

          <el-tab-pane name="settlement">
            <template #label>{{ t('finance.detail.relatedSettlement') }}</template>
            <template v-if="detail.settlement">
              <el-descriptions :column="1" border size="small">
                <el-descriptions-item :label="t('finance.settlement.settlementNo')">
                  {{ detail.settlement.settlementNo || '-' }}
                </el-descriptions-item>
                <el-descriptions-item :label="t('common.form.status')">
                  <StatusTag
                    :status="String(detail.settlement.status)"
                    i18n-prefix="finance.settlement.status"
                  />
                </el-descriptions-item>
                <el-descriptions-item :label="t('finance.settlement.amount')">
                  {{ fmtMoney(detail.settlement.amount) }}
                </el-descriptions-item>
                <el-descriptions-item :label="t('finance.settlement.customerName')">
                  {{ detail.settlement.customerName || '-' }}
                </el-descriptions-item>
                <el-descriptions-item :label="t('finance.settlement.taskNo')">
                  {{ detail.settlement.taskNo || '-' }}
                </el-descriptions-item>
                <el-descriptions-item :label="t('finance.settlement.contractNo')">
                  {{ detail.settlement.contractNo || '-' }}
                </el-descriptions-item>
              </el-descriptions>
              <div class="settle-actions">
                <el-button type="primary" plain @click="openSettlement">
                  {{ t('finance.detail.openSettlement') }}
                </el-button>
              </div>
            </template>
            <el-empty v-else :description="t('finance.detail.noSettlement')" :image-size="60" />
          </el-tab-pane>
        </el-tabs>
      </template>
    </div>

    <SettlementDetailDrawer v-model="settleVisible" :settlement-id="settleId" />
  </el-drawer>
</template>

<style scoped>
.drawer-header {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
}

.drawer-title {
  font-size: var(--bs-typography-font-size-lg);
  font-weight: 600;
}

.drawer-body {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.settle-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: var(--bs-space-3);
}
</style>
