import assert from 'node:assert/strict'
import http from 'node:http'
import { createRequire } from 'node:module'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

/**
 * 真实 Electron 冒烟（自带桩服务器，无需外部 MySQL/后端）：
 * 1) 首次启动无服务器配置 → 进入服务器设置页 → 填入目标服务器保存 → 自动进入真实 SPA 登录页；
 * 2) 预置 BIZSYS_SERVER_URL 启动 → 直接进入登录页，preload 桥可用且「客户端下载」入口存在。
 *
 * 若外部显式传 E2E_DESKTOP_SERVER_URL，则连接该真实后端而不启用内置桩服务器。
 */
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const repoRoot = path.resolve(root, '..')
const requireFromFrontend = createRequire(path.join(repoRoot, 'frontend/package.json'))
const { _electron } = requireFromFrontend('@playwright/test')
const requireDesktop = createRequire(path.join(root, 'package.json'))
const electronExecutable = requireDesktop('electron')

let stubServer = null
let targetServer = process.env.E2E_DESKTOP_SERVER_URL || ''
let apiHits = 0

if (!targetServer) {
  stubServer = http.createServer((req, res) => {
    if (req.url.startsWith('/api/')) {
      apiHits += 1
      res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' })
      if (req.url.startsWith('/api/v1/health')) {
        res.end(JSON.stringify({ code: 0, message: 'ok', data: { status: 'up' } }))
      } else if (req.url.startsWith('/api/v1/public/branding')) {
        res.end(
          JSON.stringify({
            code: 0,
            data: {
              siteName: 'HMVIC 桌面端冒烟',
              logoUrl: '',
              faviconUrl: '',
              clientDownloadUrl: '',
              wecomEnabled: false,
              emailLoginEnabled: false,
              showDemoAccounts: false,
            },
          }),
        )
      } else {
        res.end(JSON.stringify({ code: 20001, message: 'unauthorized', data: null }))
      }
      return
    }
    res.writeHead(404)
    res.end()
  })
  await new Promise((r) => stubServer.listen(0, '127.0.0.1', r))
  targetServer = `http://127.0.0.1:${stubServer.address().port}`
}

async function launch(extraEnv = {}) {
  const userData = fs.mkdtempSync(path.join(os.tmpdir(), 'bizsys-electron-smoke-'))
  const app = await _electron.launch({
    executablePath: electronExecutable,
    args: [root, '--lang=en-US'],
    cwd: root,
    env: {
      ...process.env,
      BIZSYS_USER_DATA_DIR: userData,
      BIZSYS_SERVER_URL: '',
      ...extraEnv,
    },
  })
  return {
    app,
    cleanup: async () => {
      try { await app.close() } catch { /* ignore */ }
      fs.rmSync(userData, { recursive: true, force: true })
    },
  }
}

try {
  const first = await launch()
  try {
    const win1 = await first.app.firstWindow()
    await win1.waitForLoadState('domcontentloaded')
    assert.match(win1.url(), /\/__desktop__\/setup$/, `expected setup URL, got ${win1.url()}`)
    await win1.locator('#url').fill(targetServer)
    await win1.locator('#btn').click()

    const deadline = Date.now() + 30000
    let loginWin = null
    while (Date.now() < deadline) {
      for (const w of first.app.windows()) {
        if (!w.url().includes('/__desktop__/setup') && w.url().startsWith('http://127.0.0.1:')) {
          try {
            await w.locator('.login-form input').first().waitFor({ timeout: 3000 })
            loginWin = w
            break
          } catch { /* keep polling */ }
        }
      }
      if (loginWin) break
      await new Promise((r) => setTimeout(r, 500))
    }
    if (!loginWin) console.log('windows urls at timeout:', first.app.windows().map((w) => w.url()))
  assert.ok(loginWin, 'setup flow did not reach real SPA login page within 30s')
    const bridgeInfo = await loginWin.evaluate(async () => {
      const b = window.bizsysDesktop
      if (!b || !b.isDesktop) return null
      return await b.getInfo()
    })
    assert.ok(bridgeInfo && bridgeInfo.serverUrl === targetServer, `unexpected bridge info: ${JSON.stringify(bridgeInfo)}`)
    assert.ok(apiHits > 0 || process.env.E2E_DESKTOP_SERVER_URL, 'loopback proxy did not hit API target')
    console.log('SMOKE 1 OK: setup -> loopback proxy -> real SPA login page, bridge:', JSON.stringify(bridgeInfo))
  } finally {
    await first.cleanup()
  }

  const second = await launch({ BIZSYS_SERVER_URL: targetServer })
  try {
    const win = await second.app.firstWindow()
    await win.locator('.login-form input').first().waitFor({ timeout: 30000 })
    assert.ok(win.url().startsWith('http://127.0.0.1:'), `expected loopback URL, got ${win.url()}`)
    await win.locator('.client-download-entry').first().waitFor({ timeout: 10000 })
    console.log('SMOKE 2 OK: preset server URL boots directly into SPA login page with download entry')
  } finally {
    await second.cleanup()
  }
  console.log('ELECTRON_SMOKE_ALL_OK')
} finally {
  if (stubServer) await new Promise((r) => stubServer.close(r))
}
