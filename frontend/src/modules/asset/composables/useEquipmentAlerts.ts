/**
 * 设备预警页签（B6）的列表逻辑。
 *
 * 从 `asset/pages/EquipmentList.vue` 抽出：预警列表检索、状态页签计数、
 * 行操作（处理预警）与「扫描预警」。父组件通过返回值继续使用，模板口径不变。
 */
import { computed, ref, type Ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import type { SearchField } from '@/components/list/SearchBar.vue'
import type { StatusTabItem } from '@/components/list/StatusTabs.vue'
import type { ListColumn } from '@/components/list/ListTable.vue'
import type { ActionItem } from '@/components/list/ActionBar.vue'
import { useListPage } from '@/composables/useListPage'
import { equipmentAlertCounts, listEquipmentAlerts, scanEquipmentAlerts } from '@/api/asset'
import type { EquipmentAlert } from '@/api/asset'

export interface EquipmentOption {
  value: number
  label: string
}

export interface EquipmentSelectOption {
  value: string
  label: string
}

export interface UseEquipmentAlertsOptions {
  /** 设备下拉（供「设备名称」筛选项用），由父组件加载后传入 */
  equipmentOptions: Ref<EquipmentOption[]>
  /** 行操作「处理」回调 —— 打开预警处理弹窗 */
  onHandleAlert: (row: EquipmentAlert) => void
}

const RULE_OPTIONS = [
  'maintain_overdue',
  'energy_abnormal',
  'low_utilization',
  'fault',
  'status_abnormal',
] as const
const LEVEL_OPTIONS = ['info', 'warning', 'critical'] as const

export function useEquipmentAlerts(options: UseEquipmentAlertsOptions) {
  const { t } = useI18n()

  function ruleOptions(): EquipmentSelectOption[] {
    return RULE_OPTIONS.map((s) => ({ value: s, label: t(`asset.equipment.alert.ruleOptions.${s}`) }))
  }

  function levelOptions(): EquipmentSelectOption[] {
    return LEVEL_OPTIONS.map((s) => ({ value: s, label: t(`asset.equipment.alert.levelOptions.${s}`) }))
  }

  /* ---------------- 列表检索 ---------------- */

  const alertSearch = ref<Record<string, unknown>>({
    q: '',
    equipmentId: '',
    ruleType: '',
    level: '',
  })

  const alertFields = computed<SearchField[]>(() => [
    {
      key: 'q',
      labelKey: 'asset.equipment.keyword',
      placeholderKey: 'common.form.placeholderSearch',
      width: 200,
    },
    {
      key: 'equipmentId',
      labelKey: 'asset.equipment.name',
      type: 'select',
      width: 220,
      options: options.equipmentOptions.value,
    },
    {
      key: 'ruleType',
      labelKey: 'asset.equipment.alert.ruleType',
      type: 'select',
      width: 150,
      options: ruleOptions(),
    },
    {
      key: 'level',
      labelKey: 'asset.equipment.alert.level',
      type: 'select',
      width: 130,
      options: levelOptions(),
    },
  ])

  const alertTabs = ref<StatusTabItem[]>([
    { value: 'all', labelKey: 'common.action.all', count: 0 },
    { value: 'open', labelKey: 'asset.equipment.alert.statusOptions.open', count: 0 },
    { value: 'processing', labelKey: 'asset.equipment.alert.statusOptions.processing', count: 0 },
    { value: 'closed', labelKey: 'asset.equipment.alert.statusOptions.closed', count: 0 },
  ])

  async function loadAlertCounts() {
    try {
      const data = await equipmentAlertCounts()
      const map = (data ?? {}) as unknown as Record<string, number>
      for (const tab of alertTabs.value) {
        tab.count = map[tab.value] ?? 0
      }
    } catch {
      /* 计数允许为空 */
    }
  }

  const alert = useListPage<EquipmentAlert>({
    autoLoad: false,
    fetch: async (params) => {
      const search = alertSearch.value
      const data = await listEquipmentAlerts({
        ...params,
        q: (search.q as string) || undefined,
        filters: {
          equipment_id: (search.equipmentId as string) || undefined,
          rule_type: (search.ruleType as string) || undefined,
          level: (search.level as string) || undefined,
        },
      })
      return { items: data.items ?? [], total: data.total ?? 0 }
    },
    onLoaded: () => {
      void loadAlertCounts()
    },
  })

  const alertColumns: ListColumn[] = [
    {
      prop: 'alertNo',
      labelKey: 'asset.equipment.alert.alertNo',
      width: 150,
      fixed: 'left',
      sortable: 'alert_no',
    },
    { prop: 'equipmentName', labelKey: 'asset.equipment.name', minWidth: 150 },
    {
      prop: 'ruleType',
      labelKey: 'asset.equipment.alert.ruleType',
      width: 130,
      sortable: 'rule_type',
    },
    { prop: 'level', labelKey: 'asset.equipment.alert.level', width: 110, sortable: 'level' },
    { prop: 'title', labelKey: 'asset.equipment.alert.title', minWidth: 180 },
    {
      prop: 'triggeredAt',
      labelKey: 'asset.equipment.alert.triggeredAt',
      width: 160,
      sortable: 'triggered_at',
    },
    { prop: 'status', labelKey: 'asset.equipment.alert.status', width: 110, sortable: 'status' },
    { prop: 'handlerName', labelKey: 'asset.equipment.alert.handler', width: 110 },
  ]

  /* ---------------- 行操作 ---------------- */

  function alertActions(row: EquipmentAlert): ActionItem[] {
    const acts: ActionItem[] = []
    if (row.status !== 'closed') {
      acts.push({
        key: 'handle',
        tip: 'asset.equipment.alert.handle',
        icon: 'CircleCheck',
        perm: 'asset:equipment:alert:handle',
      })
    }
    return acts
  }

  function onAlertAction(key: string, row: EquipmentAlert) {
    if (key === 'handle') options.onHandleAlert(row)
  }

  /* ---------------- 扫描预警 ---------------- */

  const scanning = ref(false)

  async function scanAlerts() {
    scanning.value = true
    try {
      const res = await scanEquipmentAlerts()
      ElMessage.success(
        t('asset.equipment.message.scanDone', {
          created: res?.created ?? 0,
          skipped: res?.skipped ?? 0,
        }),
      )
      alert.refresh()
    } catch {
      /* http 层已提示 */
    } finally {
      scanning.value = false
    }
  }

  /* ---------------- 检索重置 ---------------- */

  function resetAlertSearch() {
    alertSearch.value = { q: '', equipmentId: '', ruleType: '', level: '' }
    alert.reset()
  }

  return {
    alertSearch,
    alertFields,
    alertTabs,
    alertColumns,
    alert,
    alertActions,
    onAlertAction,
    loadAlertCounts,
    scanning,
    scanAlerts,
    resetAlertSearch,
    ruleOptions,
    levelOptions,
  }
}
