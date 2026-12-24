/**
 * 自动更新下载完成后的「关闭并安装」流程（与 Electron 解耦便于单测）。
 *
 * 为什么需要显式处理：
 * - 客户端平时点 X 只是隐藏到托盘，`autoInstallOnAppQuit` 要等应用真正退出才触发；
 * - `quitAndInstall(silent, forceRunAfter)` 会先拉起 NSIS 安装器再调用 `app.quit()`，
 *   而窗口 `beforeunload`（如未保存表单守卫）可能拦截 `app.quit()` 导致安装器干等；
 * - 因此默认采用静默参数 `(true, true)`（静默安装并在完成后重新打开应用），并在超时后
 *   销毁残留窗口（跳过 beforeunload）再调用 `app.quit()` 确保进程退出。
 */

export const QUIT_INSTALL_SILENT = true
export const QUIT_INSTALL_FORCE_RUN_AFTER = true
export const FORCE_EXIT_FALLBACK_MS = 5000

export function buildRestartDialogOptions(version: string) {
  return {
    type: 'info' as const,
    title: '客户端更新',
    message: `新版本 ${version || ''} 已下载完成`.trim(),
    detail: '点击「立即重启安装」将自动关闭当前客户端，在后台静默完成升级，并自动重新打开应用。',
    buttons: ['立即重启安装', '稍后'],
    defaultId: 0,
    cancelId: 1,
    noLink: true,
  }
}

export interface RestartInstallerDeps {
  setQuitting: (value: boolean) => void
  quitAndInstall: (silent: boolean, forceRunAfter: boolean) => void
  destroyWindows: () => void
  quitApp: () => void
  schedule: (fn: () => void, ms: number) => unknown
  cancelSchedule: (handle: unknown) => void
}

export function createRestartInstaller(deps: RestartInstallerDeps) {
  let started = false
  let fallbackTimer: unknown = null

  function restart(): void {
    if (started) return
    started = true
    deps.setQuitting(true)
    try {
      deps.quitAndInstall(QUIT_INSTALL_SILENT, QUIT_INSTALL_FORCE_RUN_AFTER)
    } catch {
      // quitAndInstall 同步抛错时仍走下方兜底退出逻辑
    }
    fallbackTimer = deps.schedule(() => {
      deps.destroyWindows()
      deps.quitApp()
    }, FORCE_EXIT_FALLBACK_MS)
  }

  function dispose(): void {
    if (fallbackTimer !== null) {
      deps.cancelSchedule(fallbackTimer)
      fallbackTimer = null
    }
  }

  return { restart, dispose, isStarted: () => started }
}
