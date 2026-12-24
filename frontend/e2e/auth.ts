import { execFileSync } from 'node:child_process'
import { expect, type Page } from '@playwright/test'

export const ADMIN_USER = process.env.E2E_ADMIN_USER ?? 'admin'
export const ADMIN_PWD = process.env.E2E_ADMIN_PASSWORD ?? 'Admin@123456'

export function captchaAnswer(captchaId: string): string {
  const container = process.env.REDIS_CONTAINER || 'bizsys-redis'
  return execFileSync(
    'docker',
    ['exec', container, 'redis-cli', '-n', process.env.E2E_REDIS_DB || '0', 'GET', `captcha:${captchaId}`],
    { encoding: 'utf-8' },
  ).trim()
}

export async function loginViaUi(
  page: Page,
  username = ADMIN_USER,
  password = ADMIN_PWD,
): Promise<void> {
  if (!new URL(page.url()).pathname.endsWith('/login')) {
    await page.goto('/login')
  }
  await page.waitForLoadState('networkidle', { timeout: 30_000 })
  const userInput = page.locator('#pane-account input').first()
  if (!(await userInput.isVisible())) {
    await page.locator('#tab-account').click()
  }
  const [capResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/api/v1/auth/captcha') && r.status() === 200),
    page.locator('.captcha-img').first().click(),
  ])
  const capJson = await capResp.json()
  const code = captchaAnswer(capJson.data.captchaId)
  await userInput.fill(username)
  await page.locator('input[type="password"]').first().fill(password)
  await page.locator('.captcha-input input').first().fill(code)
  await page.getByRole('button', { name: /^登\s*录$/ }).click()
  await expect(page).not.toHaveURL(/\/login/, { timeout: 30_000 })
  await expect(page.locator('.app-shell, .side-nav').first()).toBeVisible({ timeout: 30_000 })
}
