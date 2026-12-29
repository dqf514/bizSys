/**
 * 工作台**数据集目录**（0.52.0）。
 *
 * 「看板」= 用户从这份目录里挑出来的卡片集合。目录分两类：
 *
 * - `widget`：既有工作台卡片（自带组件）；
 * - `list`：**新增的、基于系统各域数据的列表数据集** —— 统一用 `DatasetCard.vue` 渲染，
 *   每行带 `to` 深链，点一下直接跳到对应内容（用户要的「快速跳转到对应内容」）。
 *
 * 权限：每个数据集声明 `perm` / `anyPerm`，**无权限的条目不出现在目录里**
 * （前端 `auth.hasPerm` 过滤；后端端点自己还会再校验一次，隐藏只是体验）。
 *
 * 新增数据集只需在这里加一条（`load` 返回 `DatasetRow[]`），看板编辑器与渲染自动支持。
 */
import type { Component } from 'vue'
import StatCards from './components/StatCards.vue'
import MyWorkCard from './components/MyWorkCard.vue'
import ApprovalTodoCard from './components/ApprovalTodoCard.vue'
import MyInitiatedCard from './components/MyInitiatedCard.vue'
import CcInboxCard from './components/CcInboxCard.vue'
import NotifyCard from './components/NotifyCard.vue'
import MyTasksCard from './components/MyTasksCard.vue'
import MonthCalendar from './components/MonthCalendar.vue'
import QuickLinks from './components/QuickLinks.vue'
import OaQuickApply from './components/OaQuickApply.vue'
import AiQueryCard from './components/AiQueryCard.vue'
import DigestCard from './components/DigestCard.vue'
import FinanceOverview from './components/FinanceOverview.vue'
import NavAtlas from './components/NavAtlas.vue'
import CompanyOpsCard from './components/CompanyOpsCard.vue'
import CenterOpsCard from './components/CenterOpsCard.vue'
import { getOpsBoard, listReviews, shipmentApi } from '@/api/project'
import { getMetrologyAlerts } from '@/api/metrology'
import { listEquipmentAlerts, listItems } from '@/api/asset'
import { listVisitorVisits } from '@/api/visitor'
import { listOpsItems } from '@/api/opsItem'
import i18n from '@/i18n'
import type { Span } from './boards'

/** 非组件里拼文案统一走 i18n 全局实例（不写死中文字面量） */
const t = (key: string, params: Record<string, unknown> = {}): string =>
  String(i18n.global.t(key, params))

export interface DatasetRow {
  title: string
  meta?: string
  /** 行级深链（点整行跳转） */
  to?: string
  tone?: 'danger' | 'warning' | 'info'
}

export interface DatasetDef {
  key: string
  labelKey: string
  kind: 'widget' | 'list'
  /** 默认宽度（12 栅格）：4=1/3 · 6=1/2 · 8=2/3 · 12=整行 */
  span: Span
  perm?: string
  anyPerm?: string[]
  component?: Component
  load?: () => Promise<DatasetRow[]>
  /** 卡片右上角「查看全部」 */
  link?: string
  emptyKey?: string
}

/** 防御式取字段（各域出参字段名不完全统一，取不到就跳过，不猜） */
function pick(row: Record<string, unknown>, ...keys: string[]): string {
  for (const key of keys) {
    const value = row[key]
    if (typeof value === 'string' && value.trim()) return value.trim()
    if (typeof value === 'number' && Number.isFinite(value)) return String(value)
  }
  return ''
}

function rowsOf(data: unknown, ...keys: string[]): Record<string, unknown>[] {
  const obj = (data ?? {}) as Record<string, unknown>
  for (const key of [...keys, 'items']) {
    const value = obj[key]
    if (Array.isArray(value)) return value as Record<string, unknown>[]
  }
  return []
}

const NS = 'workbench.dataset'

export const DATASETS: DatasetDef[] = [
  {
    key: 'companyOps',
    labelKey: `${NS}.companyOps`,
    kind: 'widget',
    span: 6,
    component: CompanyOpsCard,
  },
  {
    key: 'centerOps',
    labelKey: `${NS}.centerOps`,
    kind: 'widget',
    span: 6,
    component: CenterOpsCard,
  },
  /* ---------------- 既有工作台卡片 ---------------- */
  { key: 'myWork', labelKey: `workbench.widget.myWork`, kind: 'widget', span: 4, component: MyWorkCard },
  { key: 'navAtlas', labelKey: `workbench.widget.navAtlas`, kind: 'widget', span: 8, component: NavAtlas },
  { key: 'stats', labelKey: `workbench.widget.stats`, kind: 'widget', span: 12, component: StatCards },
  { key: 'approvalTodo', labelKey: `workbench.widget.approvalTodo`, kind: 'widget', span: 6, component: ApprovalTodoCard },
  { key: 'myInitiated', labelKey: `workbench.widget.myInitiated`, kind: 'widget', span: 6, component: MyInitiatedCard },
  { key: 'ccInbox', labelKey: `workbench.widget.ccInbox`, kind: 'widget', span: 6, component: CcInboxCard },
  { key: 'notify', labelKey: `workbench.widget.notify`, kind: 'widget', span: 6, component: NotifyCard },
  {
    key: 'oaQuickApply',
    labelKey: `workbench.widget.oaQuickApply`,
    kind: 'widget',
    span: 6,
    component: OaQuickApply,
    perm: 'oa:apply',
  },
  {
    key: 'financeOverview',
    labelKey: `workbench.widget.financeOverview`,
    kind: 'widget',
    span: 6,
    component: FinanceOverview,
    anyPerm: ['finance:settlement:list', 'finance:invoice:list', 'finance:payment:list'],
  },
  { key: 'myTasks', labelKey: `workbench.widget.myTasks`, kind: 'widget', span: 6, component: MyTasksCard, perm: 'task:list' },
  { key: 'calendar', labelKey: `workbench.widget.calendar`, kind: 'widget', span: 6, component: MonthCalendar, perm: 'task:list' },
  { key: 'aiQuery', labelKey: `workbench.widget.aiQuery`, kind: 'widget', span: 6, component: AiQueryCard },
  { key: 'aiDigest', labelKey: `workbench.widget.aiDigest`, kind: 'widget', span: 6, component: DigestCard },
  { key: 'quickLinks', labelKey: `workbench.widget.quickLinks`, kind: 'widget', span: 12, component: QuickLinks },

  {
    key: 'opsItemsMine',
    labelKey: `${NS}.opsItemsMine`,
    kind: 'list',
    span: 6,
    link: '/ops-items',
    emptyKey: `${NS}.empty`,
    load: async () => {
      const data = await listOpsItems({ size: 30 })
      return (data.items || [])
        .filter((r) => r.status === 'open' || r.status === 'processing')
        .slice(0, 8)
        .map((r) => ({
          title: r.title,
          meta: r.bizNo ? `${r.itemTypeLabel} · ${r.bizNo}` : r.itemTypeLabel,
          to: r.link && r.link.startsWith('/') ? r.link : '/ops-items',
          tone: r.priority === 'urgent' ? ('danger' as const) : r.priority === 'high' ? ('warning' as const) : undefined,
        }))
    },
  },
  /* ---------------- 业务数据集（列表 + 行级深链） ---------------- */
  {
    key: 'opsOverdue',
    labelKey: `${NS}.opsOverdue`,
    kind: 'list',
    span: 6,
    perm: 'project:list',
    link: '/modelcenter/ops-board',
    emptyKey: `${NS}.empty`,
    load: async () => {
      const board = await getOpsBoard()
      return board.overdueWbs.slice(0, 8).map((r) => ({
        title: `${r.wbsCode || ''} ${r.name}`.trim(),
        meta: `${r.projectNo} · ${t('workbench.dataset.overdueDays', { days: r.overdueDays ?? 0 })}`,
        to: `/modelcenter/projects/${r.projectId}`,
        tone: 'danger' as const,
      }))
    },
  },
  {
    key: 'opsPending',
    labelKey: `${NS}.opsPending`,
    kind: 'list',
    span: 6,
    perm: 'project:list',
    link: '/modelcenter/ops-board',
    emptyKey: `${NS}.empty`,
    load: async () => {
      const board = await getOpsBoard()
      return board.pendingAccept.slice(0, 8).map((r) => ({
        title: `${r.wbsCode || ''} ${r.name}`.trim(),
        meta: `${r.projectNo} · ${r.startDate || '-'}`,
        to: `/modelcenter/projects/${r.projectId}`,
        tone: 'warning' as const,
      }))
    },
  },
  {
    key: 'metrologyAlerts',
    labelKey: `${NS}.metrologyAlerts`,
    kind: 'list',
    span: 6,
    perm: 'asset:metrologyInstrument:list',
    link: '/asset/metrology/alerts',
    emptyKey: `${NS}.empty`,
    load: async () => {
      const data = await getMetrologyAlerts(30)
      return (data.items ?? []).slice(0, 8).map((r) => ({
        title: r.instrumentName || r.instrumentNo,
        meta: `${r.instrumentNo} · ${
          r.days >= 0
            ? t('workbench.dataset.dueInDays', { days: r.days })
            : t('workbench.dataset.overdueDays', { days: -r.days })
        }`,
        to: '/asset/metrology/instruments',
        tone: r.level === 'critical' ? ('danger' as const) : ('warning' as const),
      }))
    },
  },
  {
    key: 'openReviews',
    labelKey: `${NS}.openReviews`,
    kind: 'list',
    span: 6,
    perm: 'project:review:list',
    link: '/project/reviews',
    emptyKey: `${NS}.empty`,
    load: async () => {
      const data = await listReviews({ page: 1, size: 8, filters: { status: 'open' } })
      return rowsOf(data).map((r) => ({
        title: pick(r, 'title', 'name') || '-',
        meta: [pick(r, 'projectNo'), pick(r, 'revision')].filter(Boolean).join(' · '),
        to: '/project/reviews',
        tone: 'warning' as const,
      }))
    },
  },
  {
    key: 'shipmentsPending',
    labelKey: `${NS}.shipmentsPending`,
    kind: 'list',
    span: 6,
    perm: 'project:shipment:list',
    link: '/modelcenter/shipments',
    emptyKey: `${NS}.empty`,
    load: async () => {
      const data = await shipmentApi.list({ page: 1, size: 8, filters: { status: 'pending' } })
      return rowsOf(data).map((r) => ({
        title: pick(r, 'shipmentNo', 'name', 'projectName') || '-',
        meta: [pick(r, 'projectNo'), pick(r, 'planDate', 'shipDate')].filter(Boolean).join(' · '),
        to: '/modelcenter/shipments',
      }))
    },
  },
  {
    key: 'visitors',
    labelKey: `${NS}.visitors`,
    kind: 'list',
    span: 6,
    perm: 'visitor:visit:list',
    link: '/visitor/visits',
    emptyKey: `${NS}.empty`,
    load: async () => {
      const data = await listVisitorVisits({ page: 1, size: 8 })
      return rowsOf(data).map((r) => ({
        title: pick(r, 'visitorName', 'visitNo') || '-',
        meta: [pick(r, 'visitNo'), pick(r, 'hostName'), pick(r, 'visitDate', 'startTime')].filter(Boolean).join(' · '),
        to: '/visitor/visits',
      }))
    },
  },
  {
    key: 'stockAlert',
    labelKey: `${NS}.stockAlert`,
    kind: 'list',
    span: 6,
    perm: 'asset:item:list',
    link: '/asset/items',
    emptyKey: `${NS}.empty`,
    load: async () => {
      const data = await listItems({ page: 1, size: 8, filters: { low_stock: 1 } })
      return rowsOf(data).map((r) => ({
        title: pick(r, 'name', 'code') || '-',
        meta: [pick(r, 'code'), pick(r, 'stockQty', 'qty'), pick(r, 'warehouseName')].filter(Boolean).join(' · '),
        to: '/asset/items',
        tone: 'warning' as const,
      }))
    },
  },
  {
    key: 'equipmentAlerts',
    labelKey: `${NS}.equipmentAlerts`,
    kind: 'list',
    span: 6,
    perm: 'asset:equipment:list',
    link: '/assets/equipment',
    emptyKey: `${NS}.empty`,
    load: async () => {
      const data = await listEquipmentAlerts({ page: 1, size: 8, filters: { status: 'open' } })
      return rowsOf(data).map((r) => ({
        title: pick(r, 'title', 'equipmentName', 'equipmentNo') || '-',
        meta: [pick(r, 'equipmentNo'), pick(r, 'alertType', 'ruleCode')].filter(Boolean).join(' · '),
        to: '/assets/equipment',
        tone: 'danger' as const,
      }))
    },
  },
]

export const DATASET_MAP: Record<string, DatasetDef> = Object.fromEntries(DATASETS.map((d) => [d.key, d]))

/** 当前用户可用的数据集（无权限的不出现） */
export function permittedDatasets(hasPerm: (perm: string) => boolean): DatasetDef[] {
  return DATASETS.filter((d) => {
    if (d.perm && !hasPerm(d.perm)) return false
    if (d.anyPerm?.length && !d.anyPerm.some(hasPerm)) return false
    return true
  })
}

/** 默认看板的卡片（用户从没自定义过时用） */
export function defaultCards(hasPerm: (perm: string) => boolean) {
  const allowed = new Set(permittedDatasets(hasPerm).map((d) => d.key))
  return ['myWork', 'companyOps', 'centerOps', 'opsItemsMine', 'stats', 'approvalTodo', 'navAtlas', 'myInitiated', 'notify', 'quickLinks']
    .filter((k) => allowed.has(k))
    .map((k) => ({ dataset: k, span: DATASET_MAP[k]!.span }))
}
