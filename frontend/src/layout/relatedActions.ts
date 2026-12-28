/**
 * 「相关操作」路由感知配置（0.50.0）。
 *
 * 目的：用户在一个页面里想做的**下一步**常常在别的域（模型中心看数模，下一步在项目报价 /
 * 工单 / 检验；证书归档后要复核、签章在报告域…）。侧栏只能表达「我在哪」，这里表达
 * 「从这页出发最可能去哪」。
 *
 * 口径：
 * - 配置只写**目标菜单路径**，标题 / 图标 / 权限全部由菜单树派生 ——
 *   目标不在当前用户的可见菜单里就自动不显示（不会给出越权入口）；
 * - 规则按**声明顺序**匹配第一条命中（`path === match` 或 `path.startsWith(match + '/')`，
 *   详情深链 `/task/tasks/12` 也能命中 `/task/tasks`）；
 * - 同一目标只出现一次，按目标所在**顶级分区**分组，保持配置里的先后顺序。
 */
import type { MenuNode } from '@/api/types'

export interface RelatedRule {
  /** 命中这些路径前缀时生效（自身或其详情深链） */
  match: string[]
  /** 建议的相关页面（菜单路径） */
  targets: string[]
}

/* ---------------- 规则（顺序即优先级） ---------------- */

export const RELATED_RULES: RelatedRule[] = [
  // ---------- 文件管理 ----------
  {
    match: ['/knowledge/documents', '/knowledge/acl', '/knowledge/links', '/knowledge/settings'],
    targets: ['/knowledge/documents', '/knowledge/acl', '/knowledge/links', '/knowledge/settings'],
  },
  // ---------- 模型中心 ----------
  {
    match: ['/modelcenter/asset-files', '/modelcenter/cam-toolpaths', '/modelcenter/scan-checks'],
    targets: ['/projects', '/project/quotes', '/modelcenter/work-orders', '/modelcenter/inspections'],
  },
  {
    match: ['/modelcenter/clay-batches', '/modelcenter/clay-materials'],
    targets: ['/projects', '/modelcenter/work-orders', '/asset/items'],
  },
  {
    match: ['/modelcenter/work-orders', '/modelcenter/am-jobs', '/modelcenter/coat-jobs'],
    targets: [
      '/projects',
      '/assets/boms',
      '/modelcenter/kittings',
      '/modelcenter/outsourcings',
      '/modelcenter/inspections',
      '/modelcenter/change-requests',
    ],
  },
  {
    match: ['/modelcenter/kittings'],
    targets: ['/modelcenter/work-orders', '/asset/items', '/procurement/requests', '/modelcenter/outsourcings'],
  },
  {
    match: ['/modelcenter/outsourcings'],
    targets: ['/procurement/contracts', '/modelcenter/work-orders', '/modelcenter/inspections'],
  },
  {
    match: ['/modelcenter/change-requests'],
    targets: ['/projects', '/modelcenter/work-orders', '/project/reviews'],
  },
  {
    match: ['/modelcenter/inspections'],
    targets: [
      '/modelcenter/work-orders',
      '/modelcenter/nonconformities',
      '/modelcenter/capas',
      '/modelcenter/controlled-docs',
    ],
  },
  {
    match: ['/modelcenter/nonconformities', '/modelcenter/capas'],
    targets: [
      '/modelcenter/inspections',
      '/modelcenter/controlled-docs',
      '/modelcenter/internal-audits',
      '/modelcenter/quality-kpis',
    ],
  },
  {
    match: ['/modelcenter/controlled-docs', '/modelcenter/internal-audits', '/modelcenter/quality-kpis'],
    targets: ['/modelcenter/inspections', '/modelcenter/nonconformities', '/modelcenter/analytics/quality'],
  },
  {
    match: [
      '/modelcenter/env-records',
      '/modelcenter/oven-records',
      '/modelcenter/chemicals',
      '/modelcenter/waste-records',
      '/modelcenter/energy-records',
    ],
    targets: ['/modelcenter/destroy-records', '/safety/inspections', '/visitor/visits', '/assets/equipment'],
  },
  {
    match: ['/modelcenter/destroy-records'],
    targets: ['/modelcenter/chemicals', '/modelcenter/waste-records', '/visitor/visits', '/admin/audit'],
  },
  {
    match: ['/modelcenter/shipments'],
    targets: ['/projects', '/project/closures', '/crm/customers'],
  },
  {
    match: ['/modelcenter/intg-links', '/modelcenter/intg-jobs'],
    targets: ['/modelcenter/analytics/qc', '/admin/settings'],
  },
  {
    match: ['/modelcenter/analytics'],
    targets: [
      '/modelcenter/analytics/bi',
      '/modelcenter/analytics/lifecycle',
      '/modelcenter/analytics/quality',
      '/modelcenter/analytics/resource-cost',
      '/modelcenter/analytics/qc',
    ],
  },
  // ---------- 项目域 ----------
  {
    match: ['/projects'],
    targets: [
      '/project/quotes',
      '/project/reviews',
      '/project/costs',
      '/project/closures',
      '/modelcenter/shipments',
      '/crm/customers',
      '/contract/contracts',
    ],
  },
  {
    match: ['/project/quotes'],
    targets: ['/project/rate-cards', '/project/templates', '/projects', '/project/costs'],
  },
  {
    match: ['/project/rate-cards', '/project/templates'],
    targets: ['/project/quotes', '/projects'],
  },
  {
    match: ['/project/reviews'],
    targets: ['/projects', '/modelcenter/change-requests', '/project/closures'],
  },
  {
    match: ['/project/costs'],
    targets: ['/project/quotes', '/projects', '/modelcenter/analytics/resource-cost'],
  },
  {
    match: ['/project/closures'],
    targets: ['/projects', '/project/reviews', '/modelcenter/shipments'],
  },
  // ---------- 资产 / 计量 ----------
  {
    match: ['/asset/metrology'],
    targets: [
      '/asset/resources',
      '/asset/resource-checks',
      '/assets/equipment',
      '/asset-maint/maint-orders',
      '/modelcenter/inspections',
    ],
  },
  {
    match: ['/asset-maint'],
    targets: ['/assets/equipment', '/asset/metrology/instruments', '/asset/metrology/plans', '/asset/resources'],
  },
  {
    match: ['/asset/resources', '/asset/resource-checks'],
    targets: ['/asset/metrology/instruments', '/asset/metrology/certificates', '/assets/equipment', '/asset/assets'],
  },
  {
    match: ['/assets/equipment'],
    targets: ['/asset-maint/maint-orders', '/asset/metrology/instruments', '/asset/resources', '/production/capacity'],
  },
  {
    match: ['/asset/items', '/asset/ledger', '/asset/counts', '/asset/warehouses'],
    targets: ['/procurement/stock', '/asset/purchase-orders', '/asset/receipts', '/modelcenter/kittings'],
  },
  // ---------- 业务中心 ----------
  {
    match: ['/crm/customers'],
    targets: ['/contract/contracts', '/task/tasks', '/sales/quotations', '/crm/accounts'],
  },
  {
    match: ['/contract/contracts'],
    targets: ['/crm/customers', '/task/tasks', '/report/reports', '/finance/settlements'],
  },
  {
    match: ['/task/tasks'],
    targets: ['/crm/customers', '/contract/contracts', '/report/reports', '/task/samples'],
  },
  {
    match: ['/report/reports'],
    targets: ['/task/tasks', '/contract/contracts', '/asset/metrology/detection'],
  },
  {
    match: ['/finance'],
    targets: ['/contract/contracts', '/finance/settlements', '/finance/invoices', '/finance/payments'],
  },
  // ---------- 采购 ----------
  {
    match: ['/procurement'],
    targets: ['/asset/items', '/asset/purchase-orders', '/asset/receipts', '/crm/customers'],
  },
  // ---------- 访客与安全 ----------
  {
    match: ['/visitor'],
    targets: ['/visitor/guard', '/visitor/visits', '/visitor/zones', '/visitor/credentials', '/visitor/access-logs'],
  },
  {
    match: ['/safety/inspections'],
    targets: ['/visitor/visits', '/modelcenter/chemicals'],
  },
  // ---------- 行政人事 ----------
  {
    match: ['/hr'],
    targets: ['/hr/authorizations', '/hr/staff', '/hr/positions', '/admin/users'],
  },
  // ---------- 流程与办公 ----------
  {
    match: ['/oa', '/approval', '/messages'],
    targets: ['/admin/flowdefs', '/oa/apply', '/oa/my', '/messages'],
  },
  // ---------- 系统管理 ----------
  {
    match: ['/admin'],
    targets: ['/admin/audit', '/admin/recycle', '/admin/changelog', '/admin/menus'],
  },
]

/* ---------------- 解析 ---------------- */

export interface RelatedGroup {
  /** 目标所在顶级分区（用于分组标题） */
  zone: MenuNode
  items: MenuNode[]
}

interface Indexed {
  node: MenuNode
  zone: MenuNode
}

function visibleLeaves(node: MenuNode, zone: MenuNode, out: Map<string, Indexed>) {
  if (node.visible === 0) return
  if (node.menuType === 'menu' && node.path) {
    if (!out.has(node.path)) out.set(node.path, { node, zone })
    return
  }
  for (const child of node.children ?? []) visibleLeaves(child, zone, out)
}

/** 菜单树 → 路径索引（只收可见叶子；顶级目录自身作为分区） */
export function buildMenuIndex(menus: MenuNode[]): Map<string, Indexed> {
  const out = new Map<string, Indexed>()
  for (const top of menus) {
    if (top.visible === 0) continue
    if (top.menuType === 'menu') visibleLeaves(top, top, out)
    else for (const child of top.children ?? []) visibleLeaves(child, top, out)
  }
  return out
}

function hit(path: string, prefixes: string[]): boolean {
  return prefixes.some((p) => path === p || path.startsWith(`${p}/`))
}

/** 当前路由的「相关操作」分组（没有命中规则 / 目标都无权限 → 空数组） */
export function resolveRelated(path: string, menus: MenuNode[]): RelatedGroup[] {
  const rule = RELATED_RULES.find((r) => hit(path, r.match))
  if (!rule) return []
  const index = buildMenuIndex(menus)
  const groups: RelatedGroup[] = []
  const seen = new Set<string>([path])
  for (const target of rule.targets) {
    if (seen.has(target)) continue
    seen.add(target)
    const found = index.get(target)
    if (!found) continue // 无权限 / 菜单已下线 → 不给越权入口
    const group = groups.find((g) => g.zone.id === found.zone.id)
    if (group) group.items.push(found.node)
    else groups.push({ zone: found.zone, items: [found.node] })
  }
  return groups
}
