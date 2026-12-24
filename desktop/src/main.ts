import fs from 'node:fs'
import path from 'node:path'
import {
  app,
  BrowserWindow,
  dialog,
  ipcMain,
  Menu,
  Notification,
  nativeImage,
  shell,
  Tray,
  type IpcMainInvokeEvent,
} from 'electron'
import { autoUpdater } from 'electron-updater'
import { DEFAULT_SERVER_URL, normalizeServerUrl, partitionForServer, parseStoredConfig, type AppConfig } from './config'
import { startLoopbackServer, type RunningLoopback } from './loopback'
import { buildRestartDialogOptions, createRestartInstaller } from './updateFlow'

app.setName('bizsys-client')

let mainWindow: BrowserWindow | null = null
let tray: Tray | null = null
let loopback: RunningLoopback | null = null
let currentServerUrl = ''
let isQuitting = false
let updateDownloaded = false
let downloadedVersion = ''
let promptOpen = false
let restartInstaller: ReturnType<typeof createRestartInstaller> | null = null
let userConfigFile = ''
let appIconPath = ''

function resolveStaticDir(): string {
  if (process.env.BIZSYS_STATIC_DIR) return process.env.BIZSYS_STATIC_DIR
  if (app.isPackaged) return path.join(process.resourcesPath, 'frontend-dist')
  return path.resolve(__dirname, '../../frontend/dist')
}

function resolveIconPath(): string {
  if (app.isPackaged) return path.join(process.resourcesPath, 'icon.png')
  return path.resolve(__dirname, '../resources/icon.png')
}

function readServerUrl(): string {
  if (process.env.BIZSYS_SERVER_URL) {
    try {
      return normalizeServerUrl(process.env.BIZSYS_SERVER_URL)
    } catch {
      /* 环境变量非法时回落配置文件 */
    }
  }
  try {
    if (fs.existsSync(userConfigFile)) {
      const stored = parseStoredConfig(fs.readFileSync(userConfigFile, 'utf-8'))
      if (stored.serverUrl) return normalizeServerUrl(stored.serverUrl)
    }
  } catch {
    /* 配置损坏时继续读预置 */
  }
  try {
    const presetPath = app.isPackaged
      ? path.join(process.resourcesPath, 'server.json')
      : path.resolve(__dirname, '../resources/server.json')
    if (fs.existsSync(presetPath)) {
      const preset = parseStoredConfig(fs.readFileSync(presetPath, 'utf-8'))
      if (preset.serverUrl) return normalizeServerUrl(preset.serverUrl)
    }
  } catch {
    /* 预置非法时使用默认服务器 */
  }
  return DEFAULT_SERVER_URL
}

function saveServerUrl(serverUrl: string): void {
  const cfg: AppConfig = { serverUrl }
  fs.mkdirSync(path.dirname(userConfigFile), { recursive: true })
  fs.writeFileSync(userConfigFile, JSON.stringify(cfg, null, 2), 'utf-8')
  currentServerUrl = serverUrl
  rebuildTrayMenu()
}

function showAndFocus(): void {
  if (!mainWindow || mainWindow.isDestroyed()) {
    openSessionWindow()
    return
  }
  if (mainWindow.isMinimized()) mainWindow.restore()
  mainWindow.show()
  mainWindow.focus()
}

function openExternalSafe(rawUrl: string): void {
  try {
    const u = new URL(rawUrl)
    if (u.protocol === 'http:' || u.protocol === 'https:') {
      void shell.openExternal(u.toString())
    }
  } catch {
    /* 非法协议忽略 */
  }
}

function openSessionWindow(): void {
  if (loopback === null) return
  const serverUrl = currentServerUrl
  const partition = serverUrl ? partitionForServer(serverUrl) : 'persist:bizsys-setup'

  const win = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1024,
    minHeight: 680,
    show: false,
    autoHideMenuBar: true,
    backgroundColor: '#f4f5f6',
    title: 'HMVIC 业务系统',
    icon: appIconPath || undefined,
    webPreferences: {
      partition,
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: false,
    },
  })

  win.once('ready-to-show', () => {
    win.show()
  })

  win.webContents.setWindowOpenHandler(({ url }) => {
    openExternalSafe(url)
    return { action: 'deny' }
  })

  const allowedOrigin = loopback.origin
  win.webContents.on('will-navigate', (event, url) => {
    try {
      const target = new URL(url)
      if (target.origin === allowedOrigin) return
    } catch {
      /* fallthrough */
    }
    event.preventDefault()
    openExternalSafe(url)
  })

  win.on('close', (event) => {
    if (!isQuitting) {
      event.preventDefault()
      win.hide()
    }
  })

  mainWindow = win
  const devUrl = process.env.BIZSYS_DEV_URL
  if (devUrl && serverUrl) {
    void win.loadURL(devUrl)
  } else if (serverUrl) {
    void win.loadURL(`${loopback.origin}/`)
  } else {
    void win.loadURL(`${loopback.origin}/__desktop__/setup`)
  }

  win.on('closed', () => {
    if (mainWindow === win) mainWindow = null
  })
}

function rebuildTrayMenu(): void {
  if (!tray) return
  const template: Electron.MenuItemConstructorOptions[] = [
    ...(updateDownloaded
      ? [
          { label: '立即重启安装新版本', click: () => restartInstaller?.restart() },
          { type: 'separator' as const },
        ]
      : []),
    { label: '显示主窗口', click: () => showAndFocus() },
    { label: `当前服务器：${currentServerUrl || '未配置'}`, enabled: false },
    {
      label: '服务器设置…',
      click: () => {
        showAndFocus()
        if (loopback && mainWindow) {
          void mainWindow.loadURL(`${loopback.origin}/__desktop__/setup`)
        }
      },
    },
    { type: 'separator' },
    {
      label: '检查更新',
      click: () => {
        void checkUpdates(true)
      },
    },
    { type: 'separator' },
    {
      label: '退出',
      click: () => {
        isQuitting = true
        app.quit()
      },
    },
  ]
  tray.setContextMenu(Menu.buildFromTemplate(template))
}

function promptRestartToInstall(): void {
  if (promptOpen || restartInstaller?.isStarted()) return
  showAndFocus()
  const win = mainWindow && !mainWindow.isDestroyed() ? mainWindow : null
  promptOpen = true
  const opts = buildRestartDialogOptions(downloadedVersion)
  const task = win ? dialog.showMessageBox(win, opts) : dialog.showMessageBox(opts)
  void task
    .then(({ response }) => {
      promptOpen = false
      if (response === 0) {
        restartInstaller?.restart()
        return
      }
      if (Notification.isSupported()) {
        const n = new Notification({
          title: '客户端新版本已就绪',
          body: '更新包已下载完成，点此立即重启安装（也可在托盘菜单点「立即重启安装新版本」）',
          icon: appIconPath || undefined,
        })
        n.on('click', () => restartInstaller?.restart())
        n.show()
      }
    })
    .catch(() => {
      promptOpen = false
    })
}

async function checkUpdates(interactive: boolean): Promise<void> {
  if (!app.isPackaged) {
    if (interactive && mainWindow) {
      await dialog.showMessageBox(mainWindow, { type: 'info', message: '当前为开发模式，未启用自动更新。' })
    }
    return
  }
  if (interactive && updateDownloaded) {
    promptRestartToInstall()
    return
  }
  try {
    if (interactive) {
      let settled = false
      const done = (message: string) => {
        if (settled) return
        settled = true
        clearTimeout(timer)
        if (mainWindow && !mainWindow.isDestroyed()) {
          void dialog.showMessageBox(mainWindow, { type: 'info', message })
        }
      }
      const timer = setTimeout(() => done('检查更新超时，请稍后再试'), 20000)
      autoUpdater.once('update-available', () => done('发现新版本，将在后台自动下载；下载完成后会弹出重启安装提示。'))
      autoUpdater.once('update-not-available', () => done('当前已是最新版本。'))
      autoUpdater.once('error', () => done('检查更新失败，请检查网络或稍后再试'))
    }
    await autoUpdater.checkForUpdates()
  } catch {
    /* 已在 error 事件中提示 */
  }
}

function setupAutoUpdate(): void {
  if (!app.isPackaged) return
  autoUpdater.autoDownload = true
  autoUpdater.autoInstallOnAppQuit = true
  autoUpdater.on('error', (err) => {
    console.warn('[auto-updater] error:', err?.message || String(err))
  })
  autoUpdater.on('update-downloaded', (info) => {
    updateDownloaded = true
    downloadedVersion = String(info?.version || '')
    rebuildTrayMenu()
    promptRestartToInstall()
  })
  setTimeout(() => {
    void autoUpdater.checkForUpdates().catch(() => {})
  }, 15000).unref?.()
}

function registerIpc(): void {
  ipcMain.handle('desktop:get-info', () => ({
    version: app.getVersion(),
    serverUrl: currentServerUrl,
    platform: process.platform,
  }))

  ipcMain.handle('desktop:notify', (_event: IpcMainInvokeEvent, raw: unknown) => {
    const obj = (raw ?? {}) as Record<string, unknown>
    const title = typeof obj.title === 'string' ? obj.title.slice(0, 120) : ''
    const body = typeof obj.body === 'string' ? obj.body.slice(0, 300) : ''
    const route =
      typeof obj.route === 'string' && /^\/[^/]/.test(obj.route) && obj.route.length <= 200
        ? obj.route
        : ''
    if (!title || !Notification.isSupported()) return { shown: false }

    const n = new Notification({ title, body, icon: appIconPath || undefined })
    n.on('click', () => {
      showAndFocus()
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.webContents.send('desktop:navigate', route || '/approval')
      }
    })
    n.show()
    return { shown: true }
  })

  ipcMain.handle('desktop:open-server-setup', () => {
    showAndFocus()
    if (loopback && mainWindow) {
      void mainWindow.loadURL(`${loopback.origin}/__desktop__/setup`)
    }
  })

  ipcMain.handle('desktop:get-printers', async () => {
    if (!mainWindow || mainWindow.isDestroyed()) return []
    const list = await mainWindow.webContents.getPrintersAsync()
    return list.map((p) => ({ name: p.name, displayName: p.displayName }))
  })

  ipcMain.handle('desktop:print', async (_event: IpcMainInvokeEvent, raw: unknown) => {
    if (!mainWindow || mainWindow.isDestroyed()) return { ok: false, error: '窗口未打开' }
    const opts = (raw ?? {}) as Record<string, unknown>
    const deviceName = typeof opts.deviceName === 'string' ? opts.deviceName : undefined
    try {
      await mainWindow.webContents.print({
        silent: Boolean(opts.silent),
        deviceName,
        printBackground: true,
      })
      return { ok: true }
    } catch (err) {
      return { ok: false, error: err instanceof Error ? err.message : '打印失败' }
    }
  })
}

if (process.env.BIZSYS_USER_DATA_DIR) {
  app.setPath('userData', process.env.BIZSYS_USER_DATA_DIR)
} else {
  app.setPath('userData', path.join(app.getPath('appData'), 'bizsys-client'))
}

const gotLock = app.requestSingleInstanceLock()
if (!gotLock) {
  app.quit()
} else {
  app.on('second-instance', () => showAndFocus())

  app.whenReady().then(async () => {
    userConfigFile = path.join(app.getPath('userData'), 'desktop-config.json')
    appIconPath = resolveIconPath()
    currentServerUrl = readServerUrl()

    loopback = await startLoopbackServer({
      staticDir: resolveStaticDir(),
      getServerUrl: () => currentServerUrl,
      getAppVersion: () => app.getVersion(),
      onSaveServerUrl: (url) => {
        saveServerUrl(url)
        // 先让 setup 页 fetch 响应返回成功，再关闭旧会话窗口并开启绑定新服务器分区的主窗口
        setTimeout(() => {
          const prev = mainWindow
          mainWindow = null
          openSessionWindow()
          setTimeout(() => {
            if (prev && !prev.isDestroyed()) prev.destroy()
          }, 200)
        }, 300)
      },
    })

    Menu.setApplicationMenu(null)
    registerIpc()

    const iconImg = appIconPath && fs.existsSync(appIconPath) ? nativeImage.createFromPath(appIconPath) : null
    tray = new Tray(iconImg && !iconImg.isEmpty() ? iconImg.resize({ width: 16, height: 16 }) : nativeImage.createEmpty())
    tray.setToolTip('HMVIC 业务系统客户端')
    rebuildTrayMenu()
    tray.on('click', () => showAndFocus())

    openSessionWindow()
    restartInstaller = createRestartInstaller({
      setQuitting: (v) => { isQuitting = v },
      quitAndInstall: (silent, forceRunAfter) => autoUpdater.quitAndInstall(silent, forceRunAfter),
      destroyWindows: () => {
        for (const w of BrowserWindow.getAllWindows()) {
          if (!w.isDestroyed()) w.destroy()
        }
      },
      quitApp: () => app.quit(),
      schedule: (fn, ms) => setTimeout(fn, ms),
      cancelSchedule: (h) => clearTimeout(h as NodeJS.Timeout),
    })
    setupAutoUpdate()

    app.on('activate', () => {
      if (!mainWindow || mainWindow.isDestroyed()) openSessionWindow()
    })
  })

  app.on('before-quit', () => {
    isQuitting = true
  })

  app.on('will-quit', () => {
    restartInstaller?.dispose()
    if (loopback) {
      void loopback.close()
      loopback = null
    }
  })

  app.on('window-all-closed', () => {
    // 常驻托盘：所有窗口关闭不直接退出，由托盘菜单「退出」显式退出
  })
}
