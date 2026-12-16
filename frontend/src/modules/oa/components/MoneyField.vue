<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { roundHalfEven } from '@/utils/money'

interface MoneyValue {
  currency: string
  amount: number | null
  /** `null` = 汇率未填。后端 `float(None)` 会抛 TypeError → 不写 `rmb_amount`，前端必须同样留空 */
  exchange_rate: number | null
  rmb_amount: number | null
}

const props = withDefaults(defineProps<{ modelValue?: unknown; disabled?: boolean; precision?: number }>(), {
  disabled: false,
  precision: 2,
})
const emit = defineEmits<{ 'update:modelValue': [MoneyValue] }>()
const { t } = useI18n()
const currencies = ['CNY', 'USD', 'EUR', 'HKD', 'JPY', 'GBP']
const value = computed<MoneyValue>(() => {
  const raw = props.modelValue
  if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
    const item = raw as Record<string, unknown>
    return {
      currency: String(item.currency ?? 'CNY'),
      amount: item.amount == null || item.amount === '' ? null : Number(item.amount),
      // 键**缺失** → 1（后端 `value.get("exchange_rate", 1)`）；键存在但为 null → null，
      // 不能用 `?? 1` 兜成 1 —— 那样前端会显示一个后端根本不会写的 rmb_amount。
      exchange_rate:
        item.exchange_rate === undefined
          ? 1
          : item.exchange_rate === null || item.exchange_rate === ''
            ? null
            : Number(item.exchange_rate),
      rmb_amount: item.rmb_amount == null ? null : Number(item.rmb_amount),
    }
  }
  return {
    currency: 'CNY',
    amount: typeof raw === 'number' ? raw : null,
    exchange_rate: 1,
    rmb_amount: typeof raw === 'number' ? raw : null,
  }
})

/**
 * 折合人民币 —— 对齐后端 `oa/service.py::_normalize_money_values`：
 * `round(amount * rate, 2)`（Python `round(float)` = 精确二进制 half-even），
 * 且 `rate <= 0` 或非有限时**不写** `rmb_amount`。
 */
function computeRmb(amount: number | null, rate: number | null): number | null {
  if (amount == null || rate == null || !Number.isFinite(amount) || !Number.isFinite(rate) || rate <= 0) {
    return null
  }
  return roundHalfEven(amount * rate, 2)
}

const rmb = computed(() => computeRmb(value.value.amount, value.value.exchange_rate))

function patch(part: Partial<MoneyValue>) {
  const next = { ...value.value, ...part }
  next.rmb_amount = computeRmb(next.amount, next.exchange_rate)
  emit('update:modelValue', next)
}
</script>

<template>
  <div class="money-field" :class="{ 'money-field--no-rate': value.currency === 'CNY' }">
    <el-select
      :model-value="value.currency"
      :disabled="disabled"
      class="money-currency"
      :aria-label="t('oa.form.currency')"
      @update:model-value="patch({ currency: String($event) })"
    >
      <el-option v-for="currency in currencies" :key="currency" :value="currency" :label="currency" />
    </el-select>
    <el-input-number
      :model-value="value.amount ?? undefined"
      :disabled="disabled"
      :precision="precision"
      controls-position="right"
      class="money-amount"
      :placeholder="t('oa.form.amount')"
      @update:model-value="patch({ amount: $event ?? null })"
    />
    <!-- FB202612150018 #18②：CNY 不需要汇率 —— 隐藏汇率框（此前是个无标签的空框）；
         外币才显示（placeholder=折合人民币汇率）。金额不再 min=0 静默钳位，
         负数/0 由后端校验明确报错（金额必须大于 0）。 -->
    <el-input-number
      v-if="value.currency !== 'CNY'"
      :model-value="value.exchange_rate ?? undefined"
      :disabled="disabled"
      :precision="6"
      :min="0.000001"
      controls-position="right"
      class="money-rate"
      :placeholder="t('oa.form.exchangeRate')"
      @update:model-value="patch({ exchange_rate: $event == null ? null : Number($event) })"
    />
    <span class="money-rmb">{{ t('oa.form.rmbAmount', { amount: rmb ?? '-' }) }}</span>
  </div>
</template>

<style scoped>
.money-field {
  display: grid;
  grid-template-columns: 92px minmax(140px, 1fr) minmax(120px, 0.7fr);
  gap: var(--bs-space-2);
  width: 100%;
  align-items: center;
}

/* CNY 无汇率框：金额占满剩余宽度 */
.money-field--no-rate {
  grid-template-columns: 92px minmax(140px, 1fr);
}

.money-rmb {
  grid-column: 2 / -1;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

@media (max-width: 767px) {
  .money-field {
    grid-template-columns: 84px minmax(0, 1fr);
  }

  .money-rate {
    grid-column: 2;
  }

  .money-rmb {
    grid-column: 1 / -1;
  }
}
</style>
