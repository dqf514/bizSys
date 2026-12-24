import { expect, test } from '@playwright/test'
import { ADMIN_PWD, ADMIN_USER, captchaAnswer, loginViaUi } from './auth'

test.describe('登录与访问控制', () => {
  test('管理员经 UI 验证码登录进入工作台且无 401/431', async ({ page }) => {
    const badApi: string[] = []
    page.on('response', (r) => {
      if (r.url().includes('/api/') && (r.status() === 401 || r.status() === 431)) {
        badApi.push(`${r.status()} ${r.url()}`)
      }
    })

    await loginViaUi(page, ADMIN_USER, ADMIN_PWD)
    await expect(page.locator('.side-nav')).toBeVisible()
    await page.goto('/crm/customers')
    await expect(page.locator('.bs-page').first()).toBeVisible({ timeout: 30_000 })
    expect(badApi).toEqual([])
  })

  test('错误密码被拒绝并停留在登录页', async ({ page }) => {
    const [capResp] = await Promise.all([
      page.waitForResponse((r) => r.url().includes('/api/v1/auth/captcha') && r.status() === 200),
      page.goto('/login'),
    ])
    const capJson = await capResp.json()
    const code = captchaAnswer(capJson.data.captchaId)
    await page.locator('input[placeholder*="账号"]').first().fill(ADMIN_USER)
    await page.locator('input[type="password"]').first().fill('WrongPassword@999999')
    await page.locator('input[placeholder*="验证码"]').first().fill(code)
    await page.getByRole('button', { name: /^登\s*录$/ }).click()
    await expect(page).toHaveURL(/\/login/)
    await expect(page.locator('.login-card, .login-box, form').first()).toBeVisible()
  })
})
