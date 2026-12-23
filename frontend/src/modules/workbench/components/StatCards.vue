<script setup lang="ts">
import { computed, onActivated, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import WidgetShell from './WidgetShell.vue'
import CountUp from '@/components/common/CountUp.vue'
import { listApprovalTasks } from '@/api/approval'
import { listTasks, taskCounts } from '@/api/task'
import { listContracts } from '@/api/contract'
import { listCustomers } from '@/api/crm'
import { useAuthStore } from '@/stores/auth'

defineOptions({ name: 'StatCards' })

const { t } = useI18n()
const router = useRouter()
const auth = useAuthStore()

const stats = ref({
  approvalTodo: 0,
  myTasks: 0,
  contractApproving: 0,
  customerTotal: 0,
  taskTotal: 0,
})
const loading = ref(false)
/** FB202612170001 §四.16：请求失败与真实 0 必须可区分 —— 失败显示「—」而不是误导性的 0 */
const failed = ref<Record<string, boolean>>({})

interface CardDef {
  key: keyof typeof stats.value
  labelKey: string
  path: string
  color: string
  /** 无该权限时不发卡也不请求，避免 403 toast */
  perm?: string
}

const ALL_CARDS: CardDef[] = [
  { key: 'approvalTodo', labelKey: 'workbench.card.approvalTodo', path: '/approval', color: 'var(--bs-color-semantic-warning-text)' },
  { key: 'myTasks', labelKey: 'workbench.card.myTasks', path: '/task/tasks', color: 'var(--bs-color-primary)', perm: 'task:list' },
  { key: 'contractApproving', labelKey: 'workbench.card.contractApproving', path: '/contract/contracts', color: 'var(--bs-color-semantic-info)', perm: 'contract:list' },
  { key: 'customerTotal', labelKey: 'workbench.card.customerTotal', path: '/crm/customers', color: 'var(--bs-color-semantic-success)', perm: 'crm:customer:list' },
  { key: 'taskTotal', labelKey: 'workbench.card.taskTotal', path: '/task/tasks', color: 'var(--bs-color-semantic-danger)', perm: 'task:list' },
]

const cards = computed(() => ALL_CARDS.filter((c) => !c.perm || auth.hasPerm(c.perm)))

async function loadStats() {
  loading.value = true
  const safe = async (key: string, fn: () => Promise<number>, perm?: string) => {
    if (perm && !auth.hasPerm(perm)) return 0
    try {
      const v = await fn()
      failed.value[key] = false
      return v
    } catch {
      failed.value[key] = true
      return 0
    }
  }
  const [approvalTodo, myTasks, contractApproving, customerTotal, taskTotal] = await Promise.all([
    safe('approvalTodo', async () => {
      const d = await listApprovalTasks('todo', { page: 1, size: 1 })
      return d.total ?? 0
    }),
    safe('myTasks', async () => {
      const d = await listTasks({ page: 1, size: 1, filters: { owner_id: auth.user?.id } })
      return d.total ?? 0
    }, 'task:list'),
    safe('contractApproving', async () => {
      const d = await listContracts({ page: 1, size: 1, status: 'approving' })
      return d.total ?? 0
    }, 'contract:list'),
    safe('customerTotal', async () => {
      const d = await listCustomers({ page: 1, size: 1, status: 'all' })
      return d.total ?? 0
    }, 'crm:customer:list'),
    safe('taskTotal', async () => {
      try {
        const c = await taskCounts()
        // all 已经是各状态之和，避免与状态明细重复累加
        return Number(c?.all ?? 0)
      } catch {
        const d = await listTasks({ page: 1, size: 1 })
        return d.total ?? 0
      }
    }, 'task:list'),
  ])
  stats.value = { approvalTodo, myTasks, contractApproving, customerTotal, taskTotal }
  loading.value = false
}

let firstActivate = true
onMounted(() => {
  void loadStats()
})
// FB202612170001 §四.16：工作台在 KeepAlive 容器内，切回时必须重取 ——
// 否则展示的是上次离开的陈旧数字（与列表页 useListPage 的 onActivated 同口径）。
onActivated(() => {
  if (firstActivate) {
    firstActivate = false
    return
  }
  void loadStats()
})
</script>

<template>
  <WidgetShell :title="t('workbench.widget.stats')" :loading="loading">
    <div class="stat-grid bs-stagger">
      <button v-for="card in cards" :key="card.key" type="button" class="stat-card bs-hover-lift" @click="router.push(card.path)">
        <span class="stat-label">{{ t(card.labelKey) }}</span>
        <span class="stat-value" :style="{ color: card.color }">
          <!-- FB202612170001 §四.16：加载失败显示「—」，不与真实 0 混淆 -->
          <span v-if="failed[card.key]" class="stat-failed" :title="t('workbench.card.loadFailed')">—</span>
          <CountUp v-else :value="(stats as Record<string, number>)[card.key] ?? 0" />
        </span>
      </button>
    </div>
  </WidgetShell>
</template>

<style scoped>
.stat-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: var(--bs-space-3);
}

.stat-card {
  padding: var(--bs-space-3) var(--bs-space-4);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-app);
  cursor: pointer;
  text-align: left;
  transition:
    background-color var(--bs-duration) var(--bs-ease),
    border-color var(--bs-duration) var(--bs-ease);
}

.stat-card:hover {
  background: var(--bs-color-fill-hover);
  border-color: var(--bs-color-border-default);
}

.stat-label {
  display: block;
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-secondary);
}

.stat-value {
  display: block;
  margin-top: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-xxl);
  font-weight: 700;
  line-height: 1.2;
  /* 数字等宽：CountUp 动画与多卡片对齐不跳动 */
  font-variant-numeric: tabular-nums;
}

.stat-failed {
  color: var(--bs-color-fg-muted);
  font-weight: 400;
}
</style>
