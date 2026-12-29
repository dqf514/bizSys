import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import type { MenuNode } from '@/api/types'

export const componentModules = import.meta.glob('@/modules/*/pages/**/*.vue')

export function resolveComponentKey(componentKey: string): (() => Promise<unknown>) | null {
  if (!componentKey) return null
  const [mod, name] = componentKey.split('/')
  if (!mod || !name) return null
  const path = `/src/modules/${mod}/pages/${name}.vue`
  const loader = componentModules[path]
  if (!loader) {
    console.warn(`[router] component not found for key: ${componentKey} (${path})`)
    return null
  }
  return loader as () => Promise<unknown>
}

function titleFromKey(titleKey: string, fallback: string) {
  return { titleKey, title: fallback }
}

function menuToRoutes(nodes: MenuNode[], out: RouteRecordRaw[] = []) {
  for (const node of nodes) {
    if (node.menuType === 'menu' && node.path && node.componentKey) {
      const comp = resolveComponentKey(node.componentKey)
      if (comp) {
        // 路由 name 必须**全局唯一**：旧实现只取 `componentKey.split('/')[1]`，
        // 安全域 `safety/InspectionList` 与模型中心 `quality/InspectionList` 会撞名 →
        // 后者被 vue-router 忽略 → `/modelcenter/inspections` 匹配不到路由 → 守卫判 403。
        const componentName = node.componentKey.split('/')[1] ?? node.name
        const name = node.componentKey.replace(/\//g, '-')
        out.push({
          path: node.path,
          name,
          component: comp,
          meta: {
            tabKey: node.path,
            titleKey: node.titleKey,
            title: node.name,
            icon: node.icon,
            keepAlive: true,
            // KeepAlive 的 include 用**组件自己的名字**（defineOptions.name），不能改成路由名
            componentName,
            permission: node.permission,
            menuId: node.id,
          },
        })
      }
    }
    if (node.children?.length) menuToRoutes(node.children, out)
  }
  return out
}

/** Detail / edit routes opened from list pages (not menu nodes) */
export const extraRoutes: RouteRecordRaw[] = [
  {
    path: '/center-ops',
    name: 'CenterOpsBoard',
    component: () => import('@/modules/workbench/pages/CenterOpsBoard.vue'),
    meta: {
      tabKey: '/center-ops',
      titleKey: 'workbench.opsCenter.pageTitle',
      title: 'Center Operations',
      keepAlive: true,
      componentName: 'CenterOpsBoard',
    },
  },
  {
    path: '/ops-items',
    name: 'OpsItemList',
    component: () => import('@/modules/workbench/pages/OpsItemList.vue'),
    meta: {
      tabKey: '/ops-items',
      titleKey: 'workbench.opsItem.pageTitle',
      title: 'Ops Items',
      keepAlive: true,
      componentName: 'OpsItemList',
    },
  },
  // 供应商账号并入「门户账号」页（/crm/accounts?type=supplier），旧深链重定向
  {
    path: '/procurement/partners',
    name: 'PartnerAccountsRedirect',
    redirect: { path: '/crm/accounts', query: { type: 'supplier' } },
  },
  // OA「与我相关」并入流程中心（按业务类型筛选），旧深链重定向
  {
    path: '/oa/related',
    name: 'OaRelatedRedirect',
    redirect: { path: '/approval', query: { bizType: 'oa' } },
  },
  // 旧校准台账并入计量与校准 → 证书库（0.45.0）
  {
    path: '/asset-maint/calibrations',
    name: 'CalibrationsRedirect',
    redirect: { path: '/asset/metrology/certificates' },
  },
  // 扫码直达（0.48.0）：资产标签二维码指向本页，不占菜单（入口在「资源总控」页头）
  {
    path: '/asset/scan',
    name: 'AssetScan',
    component: () => import('@/modules/asset/pages/AssetScan.vue'),
    meta: {
      tabKey: '/asset/scan',
      titleKey: 'asset.resourceScan.title',
      title: 'Scan Lookup',
      keepAlive: false,
      componentName: 'AssetScan',
    },
  },
  // 全站指南（0.50.0）：侧栏左下角「反馈」下方入口，不占菜单
  {
    path: '/guide',
    name: 'Guide',
    component: () => import('@/modules/guide/pages/GuidePage.vue'),
    meta: {
      tabKey: '/guide',
      titleKey: 'common.guide.title',
      title: 'System Guide',
      keepAlive: false,
      componentName: 'GuidePage',
    },
  },
  // 模型中心·项目工作台深链（0.51.0）：从项目台账 / 运营看板点进来
  {
    path: '/modelcenter/projects/:id',
    name: 'McProjectWorkspaceDetail',
    component: () => import('@/modules/project/pages/McProjectWorkspace.vue'),
    meta: {
      tabKey: '/modelcenter/workspace',
      titleKey: 'project.center.listTitle',
      title: 'Project Workspace',
      keepAlive: false,
      componentName: 'McProjectWorkspace',
    },
  },
  // 个人档案（批次B）：头像菜单"我的信息"进入，不占菜单
  {
    path: '/profile',
    name: 'Profile',
    component: () => import('@/modules/auth/pages/Profile.vue'),
    meta: {
      tabKey: '/profile',
      titleKey: 'auth.profile.title',
      title: 'Profile',
      keepAlive: false,
      componentName: 'ProfilePage',
    },
  },
  // 知识库问答：登录可用，不占菜单（全局助手面板入口）
  {
    path: '/ai/knowledge',
    name: 'KnowledgeAsk',
    component: () => import('@/modules/ai/pages/KnowledgeAsk.vue'),
    meta: {
      tabKey: '/ai/knowledge',
      titleKey: 'menu.knowledgeAsk',
      title: 'Knowledge Q&A',
      keepAlive: true,
      componentName: 'KnowledgeAsk',
    },
  },
  // 会议系统 SSO 入口（bizSys → MeetingRoom 单向票据跳转）：侧栏「流程与办公」分区的
  // 虚拟菜单指向这里；中间页换一次性票据后新窗口打开目标系统
  {
    path: '/meeting-room',
    name: 'MeetingRoomEnter',
    component: () => import('@/modules/meeting/pages/MeetingRoomEnter.vue'),
    meta: {
      tabKey: '/meeting-room',
      titleKey: 'menu.meetingRoom',
      title: 'Meeting Room',
      keepAlive: false,
      componentName: 'MeetingRoomEnter',
    },
  },
  // 用户反馈 BBS（B13）：入口是侧栏左下角固定按钮，菜单行隐藏（只承载权限点），故走 extraRoutes
  {
    path: '/feedback',
    name: 'FeedbackList',
    component: () => import('@/modules/feedback/pages/FeedbackList.vue'),
    meta: {
      tabKey: '/feedback',
      titleKey: 'feedback.title',
      title: 'Feedback',
      keepAlive: true,
      componentName: 'FeedbackList',
    },
  },
  {
    path: '/feedback/:id',
    name: 'FeedbackDetail',
    component: () => import('@/modules/feedback/pages/FeedbackDetail.vue'),
    meta: {
      tabKey: '/feedback/detail',
      titleKey: 'feedback.detail.title',
      title: 'Feedback Detail',
      keepAlive: false,
      componentName: 'FeedbackDetail',
    },
  },
  {
    path: '/contract/contracts/new',
    name: 'ContractEditNew',
    component: () => import('@/modules/contract/pages/ContractEdit.vue'),
    meta: {
      tabKey: '/contract/contracts/new',
      titleKey: 'contract.contract.create',
      title: 'New Contract',
      keepAlive: false,
      componentName: 'ContractEdit',
    },
  },
  {
    path: '/contract/contracts/:id/edit',
    name: 'ContractEdit',
    component: () => import('@/modules/contract/pages/ContractEdit.vue'),
    meta: {
      tabKey: '/contract/contracts/edit',
      titleKey: 'contract.contract.edit',
      title: 'Edit Contract',
      keepAlive: false,
      componentName: 'ContractEdit',
    },
  },
  {
    path: '/contract/contracts/:id',
    name: 'ContractDetail',
    component: () => import('@/modules/contract/pages/ContractDetail.vue'),
    meta: {
      tabKey: '/contract/contracts/detail',
      titleKey: 'contract.contract.detail',
      title: 'Contract Detail',
      keepAlive: true,
      componentName: 'ContractDetail',
    },
  },
  // 模型中心（0.34.0）：项目报价详情走深链，列表页为菜单路由
  {
    path: '/project/quotes/:id',
    name: 'QuoteDetail',
    component: () => import('@/modules/project/pages/QuoteDetail.vue'),
    meta: {
      tabKey: '/project/quotes/detail',
      titleKey: 'project.quote.detail',
      title: 'Quote Detail',
      keepAlive: false,
      componentName: 'QuoteDetail',
    },
  },
  {
    path: '/project/reviews/:id',
    name: 'ReviewDetail',
    component: () => import('@/modules/project/pages/ReviewDetail.vue'),
    meta: {
      tabKey: '/project/reviews/detail',
      titleKey: 'project.review.detail',
      title: 'Review Detail',
      keepAlive: false,
      componentName: 'ReviewDetail',
    },
  },
  {
    path: '/project/closures/:id',
    name: 'ClosureDetail',
    component: () => import('@/modules/project/pages/ClosureDetail.vue'),
    meta: {
      tabKey: '/project/closures/detail',
      titleKey: 'project.closure.detail',
      title: 'Closure Detail',
      keepAlive: false,
      componentName: 'ClosureDetail',
    },
  },
  {
    path: '/task/tasks/new',
    name: 'TaskEditNew',
    component: () => import('@/modules/task/pages/TaskEdit.vue'),
    meta: {
      tabKey: '/task/tasks/new',
      titleKey: 'task.task.create',
      title: 'New Task',
      keepAlive: false,
      componentName: 'TaskEdit',
    },
  },
  {
    path: '/task/tasks/:id/edit',
    name: 'TaskEdit',
    component: () => import('@/modules/task/pages/TaskEdit.vue'),
    meta: {
      tabKey: '/task/tasks/edit',
      titleKey: 'task.task.edit',
      title: 'Edit Task',
      keepAlive: false,
      componentName: 'TaskEdit',
    },
  },
  {
    path: '/task/tasks/:id',
    name: 'TaskDetail',
    component: () => import('@/modules/task/pages/TaskDetail.vue'),
    meta: {
      tabKey: '/task/tasks/detail',
      titleKey: 'task.task.detail',
      title: 'Task Detail',
      keepAlive: true,
      componentName: 'TaskDetail',
    },
  },
  // 销售系统：报价编辑/模板设计页（列表页为菜单路由，这里补深链）
  {
    path: '/sales/quotations/new',
    name: 'QuotationEditNew',
    component: () => import('@/modules/sales/pages/QuotationEdit.vue'),
    meta: {
      tabKey: '/sales/quotations/new',
      titleKey: 'sales.quotation.createTitle',
      title: 'New Quotation',
      keepAlive: false,
      componentName: 'QuotationEdit',
    },
  },
  {
    path: '/sales/quotations/:id/edit',
    name: 'QuotationEdit',
    component: () => import('@/modules/sales/pages/QuotationEdit.vue'),
    meta: {
      tabKey: '/sales/quotations/edit',
      titleKey: 'sales.quotation.editTitle',
      title: 'Edit Quotation',
      keepAlive: false,
      componentName: 'QuotationEdit',
    },
  },
  {
    path: '/sales/templates/new',
    name: 'QuoteTemplateDesignerNew',
    component: () => import('@/modules/sales/pages/QuoteTemplateDesigner.vue'),
    meta: {
      tabKey: '/sales/templates/new',
      titleKey: 'sales.template.createTitle',
      title: 'New Quote Template',
      keepAlive: false,
      componentName: 'QuoteTemplateDesigner',
    },
  },
  {
    path: '/sales/templates/:id/design',
    name: 'QuoteTemplateDesigner',
    component: () => import('@/modules/sales/pages/QuoteTemplateDesigner.vue'),
    meta: {
      tabKey: '/sales/templates/design',
      titleKey: 'sales.template.designTitle',
      title: 'Template Designer',
      keepAlive: false,
      componentName: 'QuoteTemplateDesigner',
    },
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'Login',
      component: () => import('@/modules/auth/Login.vue'),
      meta: { public: true },
    },
    // B14：邮箱自助注册账号的「等待开通」页（无壳、无标签页；守卫把待开通账号一律引导到这里）
    {
      path: '/pending',
      name: 'PendingActivation',
      component: () => import('@/modules/auth/pages/PendingActivation.vue'),
      meta: { tabless: true, titleKey: 'auth.pending.title', title: 'Pending Activation' },
    },
    // 报价单打印视图：无壳干净页（打印→另存 PDF 即正式输出），需登录
    {
      path: '/sales/quotations/:id/print',
      name: 'QuotationPrint',
      component: () => import('@/modules/sales/pages/QuotationPrint.vue'),
      meta: { tabless: true, titleKey: 'sales.quotation.print', title: 'Print Quotation' },
    },
    // 知识库外部分享：公开页（凭链接令牌 + 手机验证码），无需登录，无壳干净页
    {
      path: '/knowledge/share/:token',
      name: 'KnowledgeShareAccess',
      component: () => import('@/modules/knowledge/pages/ShareAccess.vue'),
      meta: { tabless: true, public: true, titleKey: 'knowledge.share.title', title: 'Share' },
    },
    // 访客自助预约（0.44.0）：对外免登录 H5，微信里直接打开；无壳、无标签页
    {
      path: '/v',
      name: 'VisitPublic',
      component: () => import('@/modules/visitpublic/pages/VisitPublicLayout.vue'),
      meta: { tabless: true, public: true },
      children: [
        {
          path: '',
          name: 'VisitPublicHome',
          component: () => import('@/modules/visitpublic/pages/VisitHome.vue'),
          meta: { tabless: true, public: true, titleKey: 'visitor.publicApply.home.title' },
        },
        {
          path: 'apply',
          name: 'VisitPublicApply',
          component: () => import('@/modules/visitpublic/pages/VisitApply.vue'),
          meta: { tabless: true, public: true, titleKey: 'visitor.publicApply.apply.title' },
        },
        {
          path: 'my',
          name: 'VisitPublicMy',
          component: () => import('@/modules/visitpublic/pages/VisitMy.vue'),
          meta: { tabless: true, public: true, titleKey: 'visitor.publicApply.my.title' },
        },
        {
          path: 'query',
          name: 'VisitPublicQuery',
          component: () => import('@/modules/visitpublic/pages/VisitQuery.vue'),
          meta: { tabless: true, public: true, titleKey: 'visitor.publicApply.query.title' },
        },
        // 货运车辆登记（0.87.0）：双墩路大门，发货人扫码登记
        {
          path: 'freight',
          name: 'FreightPublicRegister',
          component: () => import('@/modules/visitpublic/pages/FreightRegister.vue'),
          meta: { tabless: true, public: true, titleKey: 'visitor.publicFreight.register.title' },
        },
        {
          path: 'freight/my',
          name: 'FreightPublicMy',
          component: () => import('@/modules/visitpublic/pages/FreightMy.vue'),
          meta: { tabless: true, public: true, titleKey: 'visitor.publicFreight.my.title' },
        },
      ],
    },
    // 公开通行证：已发出的二维码扫出来就是这一页（凭证码即持有凭证），不能被门户登录挡住
    {
      path: '/portal/visits/:id/pass',
      name: 'VisitPublicPass',
      component: () => import('@/modules/visitpublic/pages/VisitPass.vue'),
      meta: { tabless: true, public: true, titleKey: 'visitor.publicApply.pass.title' },
    },
    // 合作方门户：独立认证体系（bs.portal_token），守卫见 guards.ts 的 /portal 早分支
    // 旧独立登录页废弃：重定向到主登录页合作方 tab（保留 redirect 参数）
    {
      path: '/portal/login',
      redirect: (to) => ({ path: '/login', query: { ...to.query, tab: 'partner' } }),
    },
    {
      path: '/portal',
      name: 'Portal',
      component: () => import('@/modules/portal/pages/PortalLayout.vue'),
      meta: { tabless: true },
      children: [
        {
          path: '',
          name: 'PortalHome',
          component: () => import('@/modules/portal/pages/PortalHome.vue'),
          meta: { tabless: true, titleKey: 'portal.portal.home.title' },
        },
        {
          path: 'supplier-collab',
          name: 'PortalSupplierCollab',
          component: () => import('@/modules/portal/pages/PortalSupplierCollab.vue'),
          meta: { tabless: true, titleKey: 'portal.portal.supplierCollab.title' },
        },
        {
          path: 'register',
          name: 'PortalRegister',
          component: () => import('@/modules/portal/pages/PortalRegister.vue'),
          meta: { tabless: true, titleKey: 'portal.portal.register' },
        },
        {
          path: 'tenders',
          name: 'PortalTenders',
          component: () => import('@/modules/portal/pages/PortalTenderList.vue'),
          meta: { tabless: true, titleKey: 'portal.portal.tenders' },
        },
        // 旧详情深链（分享链接/我的参与）重定向为单页内选中
        {
          path: 'tenders/:id',
          redirect: (to) => ({ path: '/portal/tenders', query: { id: String(to.params.id) } }),
        },
        {
          path: 'my',
          name: 'PortalMy',
          component: () => import('@/modules/portal/pages/PortalMy.vue'),
          meta: { tabless: true, titleKey: 'portal.portal.my' },
        },
        // B2 客户自助：在线任务委托下单 / 外来人员登记
        {
          path: 'orders',
          name: 'PortalOrders',
          component: () => import('@/modules/portal/pages/PortalOrders.vue'),
          meta: { tabless: true, titleKey: 'portal.portal.entrust.title' },
        },
        {
          path: 'staff',
          name: 'PortalStaff',
          component: () => import('@/modules/portal/pages/PortalStaff.vue'),
          meta: { tabless: true, titleKey: 'portal.portal.staff.title' },
        },
        // F6：访客预约闭环（预约 → 内部审批 → 通行凭证 → 扫码签到）
        {
          path: 'visits',
          name: 'PortalVisits',
          component: () => import('@/modules/portal/pages/PortalVisits.vue'),
          meta: { tabless: true, titleKey: 'portal.portal.visits.title' },
        },
        {
          path: 'visits/:id',
          name: 'PortalVisitDetail',
          component: () => import('@/modules/portal/pages/PortalVisitDetail.vue'),
          meta: { tabless: true, titleKey: 'portal.portal.visits.detail.title' },
        },
        // F6：对外业务能力（进度 / 报告 / 对账 / 交接）
        {
          path: 'progress',
          name: 'PortalProgress',
          component: () => import('@/modules/portal/pages/PortalProgress.vue'),
          meta: { tabless: true, titleKey: 'portal.portal.progress.title' },
        },
        {
          path: 'reports',
          name: 'PortalReports',
          component: () => import('@/modules/portal/pages/PortalReports.vue'),
          meta: { tabless: true, titleKey: 'portal.portal.reports.title' },
        },
        {
          path: 'billing',
          name: 'PortalBilling',
          component: () => import('@/modules/portal/pages/PortalBilling.vue'),
          meta: { tabless: true, titleKey: 'portal.portal.billing.title' },
        },
        {
          path: 'handovers',
          name: 'PortalHandovers',
          component: () => import('@/modules/portal/pages/PortalHandovers.vue'),
          meta: { tabless: true, titleKey: 'portal.portal.handovers.title' },
        },
        // 模型中心（0.38.0）：客户只看得到本单位自己的项目 / 里程碑 / 发运
        {
          path: 'mc/projects',
          name: 'PortalMcProjects',
          component: () => import('@/modules/portal/pages/McProjectList.vue'),
          meta: { tabless: true, titleKey: 'portal.portal.mc.project.title' },
        },
        {
          path: 'mc/projects/:id',
          name: 'PortalMcProjectDetail',
          component: () => import('@/modules/portal/pages/McProjectDetail.vue'),
          meta: { tabless: true, titleKey: 'portal.portal.mc.project.detail' },
        },
        {
          path: 'mc/shipments',
          name: 'PortalMcShipments',
          component: () => import('@/modules/portal/pages/McShipmentList.vue'),
          meta: { tabless: true, titleKey: 'portal.portal.mc.shipment.title' },
        },
      ],
    },
    {
      path: '/',
      name: 'Shell',
      component: () => import('@/layout/AppShell.vue'),
      redirect: '/workbench',
      children: [
        {
          path: '/redirect/:path(.*)',
          name: 'Redirect',
          component: () => import('@/modules/common/Redirect.vue'),
          meta: { tabless: true },
        },
        {
          path: '/403',
          name: 'Forbidden',
          component: () => import('@/modules/common/Forbidden.vue'),
          meta: { tabless: true },
        },
      ],
    },
    {
      path: '/:pathMatch(.*)*',
      name: 'NotFound',
      component: () => import('@/modules/common/NotFound.vue'),
    },
  ],
})

let routesRegistered = false
const registeredNames = new Set<string>()

export function registerMenuRoutes(menus: MenuNode[]) {
  const routes = menuToRoutes(menus)
  for (const r of routes) {
    const name = r.name as string
    if (!router.hasRoute(name)) {
      router.addRoute('Shell', r)
      registeredNames.add(name)
    }
  }
  for (const r of extraRoutes) {
    const name = r.name as string
    if (!router.hasRoute(name)) {
      router.addRoute('Shell', r)
      registeredNames.add(name)
    }
  }
  routesRegistered = true
  return routes
}

export function isRoutesRegistered() {
  return routesRegistered
}

export function resetRoutes() {
  for (const name of registeredNames) {
    if (router.hasRoute(name)) router.removeRoute(name)
  }
  registeredNames.clear()
  routesRegistered = false
}

export { titleFromKey }
export default router
