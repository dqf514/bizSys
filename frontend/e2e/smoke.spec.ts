import { execFileSync } from 'node:child_process'
import { expect, test, type Page } from '@playwright/test'

function captchaAnswer(captchaId: string): string {
  const container = process.env.REDIS_CONTAINER || 'bizsys-redis'
  return execFileSync('docker', ['exec', container, 'redis-cli', '-n', process.env.E2E_REDIS_DB || '0', 'GET', `captcha:${captchaId}`], {
    encoding: 'utf-8',
  }).trim()
}

async function loginViaUi(page: Page) {
  const badApi: string[] = []
  page.on('response', (r) => {
    if (r.url().includes('/api/') && (r.status() === 401 || r.status() === 431)) {
      badApi.push(`${r.status()} ${r.url()}`)
    }
  })
  const [capResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/api/v1/auth/captcha') && r.status() === 200),
    page.goto('/login'),
  ])
  const capJson = await capResp.json()
  const code = captchaAnswer(capJson.data.captchaId)

  const userInput = page.locator('#pane-account input').first()
  if (!(await userInput.isVisible())) {
    await page.locator('#tab-account').click()
  }
  await userInput.fill('admin')
  await page.locator('input[type="password"]').first().fill(process.env.E2E_ADMIN_PASSWORD || 'Admin@123456')
  await page.locator('.captcha-input input').first().fill(code)
  await page.getByRole('button', { name: /^登\s*录$/ }).click()
  await expect(page).not.toHaveURL(/\/login/, { timeout: 30_000 })
  expect(badApi).toEqual([])
}

test.describe('bizSys 核心冒烟（真实浏览器 + 真实后端）', () => {
  test('登录页与公开访客 H5 正常渲染且无横向溢出', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/login')
    await expect(page.getByRole('button', { name: /^登\s*录$/ })).toBeVisible()

    await page.goto('/v')
    await expect(page.getByText('我要预约').first()).toBeVisible()
    const dims = await page.evaluate(() => ({
      sw: document.documentElement.scrollWidth,
      iw: window.innerWidth,
    }))
    expect(dims.sw).toBeLessThanOrEqual(dims.iw)
  })

  test('超管经同源代理登录不出现 431，核心列表页加载成功且移动按钮不越界', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await loginViaUi(page)

    for (const path of ['/contract/contracts', '/crm/customers', '/approval']) {
      await page.goto(path)
      await expect(page.locator('.bs-page').first()).toBeVisible({ timeout: 30_000 })
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
      expect(overflow).toBeLessThanOrEqual(0)
    }

    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/crm/customers')
    await expect(page.locator('.mobile-dock')).toBeVisible({ timeout: 30_000 })
    await page.waitForTimeout(2000)
    const btnRightMax = await page.evaluate(() =>
      Math.max(
        0,
        ...[...document.querySelectorAll('.bs-page-actions button, .page-header button')]
          .map((b) => (b.getBoundingClientRect().width > 0 ? b.getBoundingClientRect().right : 0)),
      ),
    )
    expect(btnRightMax).toBeLessThanOrEqual(391)
  })
})
