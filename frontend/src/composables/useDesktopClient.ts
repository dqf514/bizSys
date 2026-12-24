import { onUnmounted } from 'vue'
import { useI18n } from 'vue-i18n'
import type { Router } from 'vue-router'
import { getAccessToken, request } from '@/api/http'

export interface DesktopBridgeLike {
  isDesktop?: boolean
  showNotification: (p: { title: string; body?: string; route?: string }) => Promise<{ shown: boolean }>
  onNavigate: (callback: (route: string) => void) => () => void
  openServerSetup?: () => Promise<void>
}

export function getDesktopBridge(): DesktopBridgeLike | null {
  if (typeof window === 'undefined') return null
  const b = (window as unknown as { bizsysDesktop?: DesktopBridgeLike }).bizsysDesktop
  return b && b.isDesktop ? b : null
}

/** 首次采样只建立基线不弹通知；仅未读数增加时提醒（阅读消息后未读数下降不误报） */
export function shouldNotifyUnread(prev: number | null, next: number): boolean {
  return prev !== null && Number.isFinite(next) && next > prev && next > 0
}

/** 只允许站内单斜杠路径，防止通知点击跳入外部 URL 或协议 */
export function isSafeRoutePath(route: unknown): route is string {
  return typeof route === 'string' && route.startsWith('/') && !route.startsWith('//') && route.length <= 200
}

/**
 * Electron 桌面壳增强（纯浏览器/PWA 下自动为空操作）：
 * - 桌面原生通知点击后跳转对应站内路由；
 * - 每 60s 静默轮询未读消息计数，发现新增时弹系统通知（静默请求，断网不弹错误 toast）。
 */
export function useDesktopClient(router: Router) {
  const bridge = getDesktopBridge()
  if (!bridge) return { enabled: false }

  const { t } = useI18n()
  let prevUnread: number | null = null
  let disposed = false

  async function pollUnread() {
    if (disposed) return
    if (!getAccessToken()) {
      prevUnread = null
      return
    }
    try {
      const data = await request<{ count: number }>({
        url: '/admin/notifies/unread-count',
        method: 'get',
        silent: true,
        timeout: 15000,
      })
      const count = Number(data?.count ?? 0)
      if (!shouldNotifyUnread(prevUnread, count)) {
        prevUnread = count
        return
      }
      prevUnread = count
      await bridge!.showNotification({
        title: t('common.desktop.notifyTitle'),
        body: t('common.desktop.notifyBody', { n: count }),
        route: '/approval',
      })
    } catch {
      /* 后台轮询静默失败，下一轮再试 */
    }
  }

  const offNavigate = bridge.onNavigate((route) => {
    if (isSafeRoutePath(route)) void router.push(route)
  })

  const firstTimer = window.setTimeout(() => void pollUnread(), 8000)
  const intervalTimer = window.setInterval(() => void pollUnread(), 60000)

  onUnmounted(() => {
    disposed = true
    window.clearTimeout(firstTimer)
    window.clearInterval(intervalTimer)
    offNavigate()
  })

  return { enabled: true, pollUnread }
}
