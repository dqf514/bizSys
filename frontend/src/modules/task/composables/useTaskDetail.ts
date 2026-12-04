/**
 * 任务详情面板的**纯逻辑层**（不含模板）：详情加载 / 状态派生 / 关联数据（报告、进度、关联面板）加载。
 *
 * 从 `TaskDetailPanel.vue` 抽出，父组件继续通过返回值使用同一批状态，
 * 对外行为（请求顺序、派生口径、关联面板发布时机）保持不变。
 */
import { computed, onActivated, onDeactivated, onUnmounted, ref, watch, type Ref } from 'vue'
import { getTask } from '@/api/task'
import { listReports } from '@/api/report'
import { listTaskProgress } from '@/api/ai'
import { useContextStore, type ContextSection } from '@/stores/context'
import type { Report, Task, TaskItem, TaskLog, TaskProgressLogItem, TaskSample } from '@/api/types'

export function useTaskDetail(taskId: Ref<number>, onLoaded: (task: Task) => void) {
  const context = useContextStore()

  const detail = ref<Task | null>(null)
  const items = ref<TaskItem[]>([])
  const samples = ref<TaskSample[]>([])
  const logs = ref<TaskLog[]>([])
  const reports = ref<Report[]>([])
  const reportsTotal = ref(0)
  const reportsLoading = ref(false)
  const loading = ref(false)
  const activeTab = ref('basic')

  const status = computed(() => detail.value?.status ?? '')
  // 与后端一致：条目增改允许 in_progress（draft 走编辑页）；删除仅 draft
  const canMaintainItems = computed(() => status.value === 'in_progress')
  const canMaintainSamples = computed(() => ['draft', 'in_progress'].includes(status.value))
  const isDraft = computed(() => status.value === 'draft')
  // 与后端一致：草稿/已驳回可进入编辑页
  const canEdit = computed(() => ['draft', 'rejected'].includes(status.value))

  async function loadReports() {
    if (!taskId.value) return
    reportsLoading.value = true
    try {
      const data = await listReports({ page: 1, size: 100, filters: { task_id: taskId.value } })
      reports.value = data.items ?? []
      reportsTotal.value = data.total ?? reports.value.length
    } catch {
      reports.value = []
      reportsTotal.value = 0
    } finally {
      reportsLoading.value = false
    }
  }

  /* ---------- 进度记录（拍照记进度：AI 草稿 → 人工确认落库） ---------- */
  const progressLogs = ref<TaskProgressLogItem[]>([])
  const progressLoading = ref(false)

  async function loadProgress() {
    if (!taskId.value) return
    progressLoading.value = true
    try {
      progressLogs.value = (await listTaskProgress(taskId.value)).items
    } catch {
      progressLogs.value = []
    } finally {
      progressLoading.value = false
    }
  }

  /* ---------- 关联面板 ---------- */
  function publishContext() {
    const d = detail.value
    if (!d) return
    const sections: ContextSection[] = []
    if (d.contractId) {
      sections.push({
        key: 'contract',
        title: 'common.context.relatedContract',
        type: 'links',
        items: [{ label: d.contractNo || String(d.contractId), to: `/contract/contracts/${d.contractId}` }],
      })
    }
    if (d.customerId) {
      sections.push({
        key: 'customer',
        title: 'common.context.customer',
        type: 'links',
        items: [
          {
            label: d.customerName || String(d.customerId),
            to: `/crm/customers?detail=${d.customerId}`,
          },
        ],
      })
    } else {
      sections.push({
        key: 'customer',
        title: 'common.context.customer',
        type: 'fields',
        items: [{ label: 'task.task.customerName', value: d.customerName || '-' }],
      })
    }
    const needReport = items.value.filter((i) => i.needReport).length
    const sealed = items.value.filter((i) => i.reportStatus === 'sealed').length
    const uploadedNotSealed = items.value.filter((i) => i.reportStatus && i.reportStatus !== 'sealed').length
    sections.push({
      key: 'reportProgress',
      title: 'common.context.reportProgress',
      type: 'stats',
      items: [
        { label: 'common.context.needReport', value: needReport },
        { label: 'common.context.sealed', value: sealed },
        { label: 'common.context.pendingSeal', value: uploadedNotSealed, emphasize: uploadedNotSealed > 0 },
      ],
    })
    context.publish({ title: d.taskName, subtitle: d.taskNo, recordKey: `task:${d.id}`, sections })
  }

  async function load() {
    if (!taskId.value) return
    loading.value = true
    try {
      const data = await getTask(taskId.value)
      detail.value = data
      items.value = data.items ?? []
      samples.value = data.samples ?? []
      logs.value = data.logs ?? []
      onLoaded(data)
      publishContext()
    } catch {
      detail.value = null
    } finally {
      loading.value = false
    }
    void loadReports()
    void loadProgress()
  }

  // used both as a routed page (keep-alive) and inside the TaskList quick-view drawer:
  // re-publish when re-activated, clear when deactivated or unmounted (drawer close)
  onActivated(() => {
    if (detail.value) publishContext()
  })
  onDeactivated(() => context.clear())
  onUnmounted(() => context.clear())

  watch(
    () => taskId.value,
    () => {
      activeTab.value = 'basic'
      void load()
    },
    { immediate: true },
  )

  return {
    detail,
    items,
    samples,
    logs,
    reports,
    reportsTotal,
    reportsLoading,
    loading,
    activeTab,
    status,
    canMaintainItems,
    canMaintainSamples,
    isDraft,
    canEdit,
    progressLogs,
    progressLoading,
    load,
    loadReports,
    loadProgress,
  }
}
