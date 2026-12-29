import type { Router } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useTabsStore } from '@/stores/tabs'
import { clearTokens } from '@/api/http'
import { getPortalToken, setPortalUnauthorizedHandler } from '@/api/portalHttp'
import { registerMenuRoutes, isRoutesRegistered } from './index'
import { recordVisit } from '@/layout/navVisits'

const PUBLIC_PATHS = ['/login']
// 公开前缀路径（外部分享链接：凭令牌 + 手机验证码，无需登录；访客自助预约 /v/*）
const PUBLIC_PREFIX_PATHS = ['/knowledge/share', '/v']
// 公开通行证（二维码里的链接）：凭证码即持有凭证，**必须在 /portal 分支之前放行**，
// 否则会被 PORTAL_AUTH_REQUIRED 的 `/portal/visits` 前缀挡到门户登录页
const PUBLIC_PORTAL_PASS_RE = /^\/portal\/visits\/\d+\/pass$/
// 门户「我的」类页面需要门户 token；公告浏览与门户首页对外公开
const PORTAL_AUTH_REQUIRED = [
  '/portal/my',
  '/portal/orders',
  '/portal/staff',
  '/portal/visits',
  '/portal/progress',
  '/portal/reports',
  '/portal/billing',
  '/portal/handovers',
  '/portal/supplier-collab',
]
// 合作方门户 shell 内的路径（独立认证体系，公开浏览）
const PORTAL_SHELL_PATHS = [
  '/portal/tenders',
  '/portal/my',
  '/portal/orders',
  '/portal/staff',
  '/portal/visits',
  '/portal/progress',
  '/portal/reports',
  '/portal/billing',
  '/portal/handovers',
  '/portal/register',
  '/portal/login',
]

/**
 * 是否属于合作方门户 shell。
 * /portal 本身是 shell 根；/portal/orders 等是**员工壳内**的页面（在线委托台账），
 * 走员工登录与动态路由注册，不能被门户的公开浏览规则放行。
 */
function isPortalShellPath(path: string): boolean {
  if (path === '/portal') return true
  return PORTAL_SHELL_PATHS.some((p) => path === p || path.startsWith(`${p}/`))
}

/** 动态 chunk 加载失败的特征（发版/重启后浏览器仍持有旧模块图时的典型报错） */
function isChunkLoadError(err: unknown): boolean {
  const msg = String((err as Error)?.message ?? err ?? '')
  return (
    msg.includes('Failed to fetch dynamically imported module') ||
    msg.includes('error loading dynamically imported module') ||
    msg.includes('Loading chunk') ||
    msg.includes('Importing a module script failed')
  )
}

/** 一次性自动刷新：旧 chunk 404 时整页刷新拿到新资源；同一路径只试一次，避免死循环 */
function reloadOnce(path: string) {
  const key = `bs.chunkReload:${path}`
  if (sessionStorage.getItem(key)) return
  sessionStorage.setItem(key, '1')
  window.location.reload()
}

export function setupGuards(router: Router) {
  // 门户 token 失效时走路由内跳转（保留 SPA 状态与已填表单），不整页刷新
  setPortalUnauthorizedHandler(() => {
    const redirect = router.currentRoute.value.fullPath
    if (router.currentRoute.value.path.startsWith('/login')) return
    router.replace({ path: '/login', query: { redirect, tab: 'partner' } })
  })

  // 懒加载路由组件失败（多见于发版后旧页面未刷新）→ 自动刷新一次
  router.onError((err, to) => {
    if (isChunkLoadError(err)) reloadOnce(to.fullPath || to.path)
  })

  router.beforeEach(async (to) => {
    const auth = useAuthStore()

    // 合作方门户：公告公开浏览，仅个人工作台需要门户 token；登录已并入主登录页合作方 tab
    if (to.path.startsWith('/portal')) {
      // 访客通行二维码：公开只读页（0.44.0），不能要求门户登录
      if (PUBLIC_PORTAL_PASS_RE.test(to.path)) return true
      if (isPortalShellPath(to.path)) {
        if (PORTAL_AUTH_REQUIRED.some((p) => to.path.startsWith(p)) && !getPortalToken()) {
          return { path: '/login', query: { redirect: to.fullPath, tab: 'partner' } }
        }
        return true
      }
      // 员工壳内的 /portal/* 页面：继续往下走员工登录 + 动态路由注册
    }

    // 外部分享页：公开访问（不需要登录态），也不注册到标签页
    if (PUBLIC_PREFIX_PATHS.some((p) => to.path === p || to.path.startsWith(`${p}/`))) {
      return true
    }

    if (PUBLIC_PATHS.includes(to.path)) {
      // 合作方 tab 独立于员工会话，已登录员工仍可切换过去登录门户账号
      if (auth.isLoggedIn && auth.loaded && to.query.tab !== 'partner') {
        return { path: '/' }
      }
      return true
    }

    if (!auth.token) {
      return { path: '/login', query: { redirect: to.fullPath } }
    }

    // ensure profile + menus loaded, dynamic routes registered
    if (!auth.loaded || !isRoutesRegistered()) {
      try {
        if (!auth.loaded) await auth.fetchMe()
        if (auth.menus?.length) registerMenuRoutes(auth.menus)
        else registerMenuRoutes([])
        // retry navigation so newly added routes can match.
        // NOTE: must be path-only — spreading `to` carries name:'NotFound' (catch-all
        // matched first) and named resolution would land on NotFound again.
        // path 字符串里的 query 不会被解析（vue-router 只在 resolve 字符串 fullPath 时才拆），
        // 必须显式带上 query/hash，否则 ?detail= 深链在整页刷新后丢失。
        return { path: to.path, query: to.query, hash: to.hash, replace: true }
      } catch {
        clearTokens()
        auth.token = ''
        return { path: '/login', query: { redirect: to.fullPath } }
      }
    }

    // B14：邮箱自助注册的「待开通」账号没有部门也没有任何权限点 —— 一律停在等待开通页
    if (auth.isPending) {
      return to.path === '/pending' ? true : { path: '/pending', replace: true }
    }
    if (to.path === '/pending') return { path: '/' }

    return true
  })

  // 未匹配到任何路由：路径在菜单全集里 → 403（无权限）；否则 → 404
  router.beforeEach((to) => {
    if (to.name !== 'NotFound') return true
    const auth = useAuthStore()
    if (auth.loaded && auth.allMenuPaths.includes(to.path)) {
      return { name: 'Forbidden', query: { path: to.fullPath }, replace: true }
    }
    return true
  })

  router.afterEach((to) => {
    // 导航成功即清除该路径的自动刷新标记，下次发版仍可自愈
    sessionStorage.removeItem(`bs.chunkReload:${to.fullPath}`)
    // 导航检索（0.40.0）：只记**菜单页**，详情深链（/task/tasks/12）不占访问记录名额。
    // 全局单点记录，侧栏 / 命令面板 / 移动端抽屉不再各自计数。
    const authForVisit = useAuthStore()
    if (authForVisit.loaded && authForVisit.allMenuPaths.includes(to.path)) {
      recordVisit(to.path)
    }
    if (to.path.startsWith('/login') || isPortalShellPath(to.path)) return
    // redirect / NotFound / Forbidden are transient — never open tabs for them
    if (to.meta?.tabless || to.name === 'NotFound' || to.name === 'Forbidden') return
    const tabs = useTabsStore()
    tabs.openFromRoute(to)
  })
}
