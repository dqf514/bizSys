<script setup lang="ts">
import { computed, onActivated, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import WidgetShell from './WidgetShell.vue'
import CountUp from '@/components/common/CountUp.vue'
import { listInvoices, listPayments, listSettlements } from '@/api/finance'
import { useAuthStore } from '@/stores/auth'

defineOptions({ name: 'FinanceOverview' })

const { t } = useI18n()
const router = useRouter()
const auth = useAuthStore()

interface StatDef {
  key: string
  labelKey: string
  path: string
  perm: string
  color: string
}

const DEFS: StatDef[] = [
  {
    key: 'settlementPending',
    labelKey: 'workbench.finance.settlementPending',
    path: '/finance/settlements',
    perm: 'finance:settlement:list',
    color: 'var(--bs-color-semantic-warning)',
  },
  {
    key: 'invoiceApproving',
    labelKey: 'workbench.finance.invoiceApproving',
    path: '/finance/invoices',
    perm: 'finance:invoice:list',
    color: 'var(--bs-color-semantic-info)',
  },
  {
    key: 'paymentTotal',
    labelKey: 'workbench.finance.paymentTotal',
    path: '/finance/payments',
    perm: 'finance:payment:list',
    color: 'var(--bs-color-semantic-success)',
  },
]

const visibleDefs = computed(() => DEFS.filter((d) => auth.hasPerm(d.perm)))

const values = ref<Record<string, number>>({})
const loading = ref(false)
/** FB202612170001 §四.16：失败与真实 0 可区分（失败显示「—」） */
const failed = ref<Record<string, boolean>>({})

async function load() {
  loading.value = true
  const safeTotal = async (key: string, fn: () => Promise<{ total?: number }>) => {
    try {
      const v = (await fn()).total ?? 0
      failed.value[key] = false
      return v
    } catch {
      failed.value[key] = true
      return 0
    }
  }
  const tasks: Record<string, () => Promise<number>> = {
    settlementPending: () => safeTotal('settlementPending', () => listSettlements({ page: 1, size: 1, status: 'pending' })),
    invoiceApproving: () => safeTotal('invoiceApproving', () => listInvoices({ page: 1, size: 1, status: 'approving' })),
    paymentTotal: () => safeTotal('paymentTotal', () => listPayments({ page: 1, size: 1 })),
  }
  const out: Record<string, number> = {}
  await Promise.all(
    visibleDefs.value.map(async (d) => {
      out[d.key] = (await tasks[d.key]?.()) ?? 0
    }),
  )
  values.value = out
  loading.value = false
}

let firstActivate = true
onMounted(() => {
  void load()
})
// KeepAlive 切回时重取（与 StatCards 同口径，FB202612170001 §四.16）
onActivated(() => {
  if (firstActivate) {
    firstActivate = false
    return
  }
  void load()
})
</script>

<template>
  <WidgetShell :title="t('workbench.widget.financeOverview')" :loading="loading">
    <div class="fin-grid">
      <button v-for="d in visibleDefs" :key="d.key" type="button" class="fin-card" @click="router.push(d.path)">
        <span class="fin-label">{{ t(d.labelKey) }}</span>
        <span class="fin-value" :style="{ color: d.color }">
          <span v-if="failed[d.key]" class="fin-failed" :title="t('workbench.card.loadFailed')">—</span>
          <CountUp v-else :value="values[d.key] ?? 0" />
        </span>
      </button>
    </div>
  </WidgetShell>
</template>

<style scoped>
.fin-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: var(--bs-space-3);
}

.fin-card {
  padding: var(--bs-space-3) var(--bs-space-4);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-app);
  cursor: pointer;
  text-align: left;
}

.fin-card:hover {
  border-color: var(--bs-color-primary);
}

.fin-label {
  display: block;
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-secondary);
}

.fin-value {
  display: block;
  margin-top: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-xxl);
  font-weight: 700;
  line-height: 1.2;
}

.fin-failed {
  color: var(--bs-color-fg-muted);
  font-weight: 400;
}
</style>
