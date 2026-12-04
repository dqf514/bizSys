/**
 * 安全巡检域（B8）三个页签的**状态页签 + 计数**。
 *
 * 计数口径与重构前完全一致：每个页签的 `count` 取后端 `…/counts` 下发的同名键，
 * 后端没下发则落 0（`counts[tab.value] ?? 0`，**不做累加**）；`all` 也是后端下发的值。
 * 计数失败静默吞掉（列表照常显示）。
 */
import { ref } from 'vue'
import type { StatusTabItem } from '@/components/list/StatusTabs.vue'
import { safetyHazardCounts, safetyInspectionCounts, safetyPlanCounts } from '@/api/safety'

export function useSafetyCounts() {
  /* ---------------- 巡检计划 ---------------- */
  const planTabs = ref<StatusTabItem[]>([
    { value: 'all', labelKey: 'common.action.all', count: 0 },
    { value: 'active', labelKey: 'safety.plan.statusActive', count: 0 },
    { value: 'paused', labelKey: 'safety.plan.statusPaused', count: 0 },
    { value: 'finished', labelKey: 'safety.plan.statusFinished', count: 0 },
  ])

  async function loadPlanCounts() {
    try {
      const counts = (await safetyPlanCounts()) ?? {}
      for (const tab of planTabs.value) {
        tab.count = counts[tab.value] ?? 0
      }
    } catch {
      /* 计数失败不影响列表 */
    }
  }

  /* ---------------- 巡检记录 ---------------- */
  const inspectionTabs = ref<StatusTabItem[]>([
    { value: 'all', labelKey: 'common.action.all', count: 0 },
    { value: 'draft', labelKey: 'safety.inspection.statusDraft', count: 0 },
    { value: 'submitted', labelKey: 'safety.inspection.statusSubmitted', count: 0 },
    { value: 'closed', labelKey: 'safety.inspection.statusClosed', count: 0 },
  ])

  async function loadInspectionCounts() {
    try {
      const counts = (await safetyInspectionCounts()) ?? {}
      for (const tab of inspectionTabs.value) {
        tab.count = counts[tab.value] ?? 0
      }
    } catch {
      /* 计数失败不影响列表 */
    }
  }

  /* ---------------- 隐患 ---------------- */
  const hazardTabs = ref<StatusTabItem[]>([
    { value: 'all', labelKey: 'common.action.all', count: 0 },
    { value: 'open', labelKey: 'safety.hazard.statusOpen', count: 0 },
    { value: 'rectifying', labelKey: 'safety.hazard.statusRectifying', count: 0 },
    { value: 'verified', labelKey: 'safety.hazard.statusVerified', count: 0 },
    { value: 'closed', labelKey: 'safety.hazard.statusClosed', count: 0 },
  ])

  async function loadHazardCounts() {
    try {
      const counts = (await safetyHazardCounts()) ?? {}
      for (const tab of hazardTabs.value) {
        tab.count = counts[tab.value] ?? 0
      }
    } catch {
      /* 计数失败不影响列表 */
    }
  }

  return {
    planTabs,
    inspectionTabs,
    hazardTabs,
    loadPlanCounts,
    loadInspectionCounts,
    loadHazardCounts,
  }
}
