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
    if (!(await page.locator('#pane-account input').first().isVisible())) {
      await page.locator('#tab-account').click()
    }
    await page.locator('#pane-account input').first().fill(ADMIN_USER)
    await page.locator('input[type="password"]').first().fill('WrongPassword@999999')
    await page.locator('.captcha-input input').first().fill(code)
    await page.getByRole('button', { name: /^登\s*录$/ }).click()
    await expect(page).toHaveURL(/\/login/)
    await expect(page.locator('.login-card, .login-box, form').first()).toBeVisible()
  })
})


test.describe('邮箱登录后缀下拉与记住用户名', () => {
  test('邮箱 tab 在左侧默认激活、后缀只允许下拉选项并按所选后缀提交', async ({ page }) => {
    await page.route('**/api/v1/public/branding', (route) =>
      route.fulfill({
        contentType: 'application/json',
        body: JSON.stringify({
          code: 0,
          message: 'ok',
          data: {
            siteName: 'E2E',
            logoUrl: '',
            faviconUrl: '',
            clientDownloadUrl: 'https://example.invalid/client.exe',
            wecomEnabled: false,
            emailLoginEnabled: true,
            emailDomains: ['example.cn', 'sub.example.cn'],
            showDemoAccounts: false,
          },
        }),
      }),
    )
    await page.route('**/api/v1/auth/captcha', (route) =>
      route.fulfill({
        contentType: 'application/json',
        body: JSON.stringify({ code: 0, message: 'ok', data: { captchaId: 'mock-cid', svg: '<svg xmlns="http://www.w3.org/2000/svg"></svg>' } }),
      }),
    )
    let sentEmail = ''
    await page.route('**/api/v1/auth/email-code', async (route) => {
      sentEmail = (route.request().postDataJSON() as { email?: string })?.email || ''
      await route.fulfill({
        contentType: 'application/json',
        body: JSON.stringify({ code: 0, message: 'ok', data: { target: 'e***@sub.example.cn', cooldown: 60 } }),
      })
    })

    await page.goto('/login')
    await expect(page.locator('#tab-email')).toBeVisible({ timeout: 30_000 })
    await expect(page.locator('#tab-email')).toHaveAttribute('aria-selected', 'true')
    const eb = await page.locator('#tab-email').boundingBox()
    const ab = await page.locator('#tab-account').boundingBox()
    expect(eb && ab && eb.x < ab.x).toBe(true)

    await page.locator('.email-domain-select').click()
    const items = page.locator('.el-select-dropdown__item:visible')
    await expect(items).toHaveCount(2)
    await items.nth(1).click()
    await page.locator('.email-combo-item input').first().fill('Employee1')
    await page.getByRole('button', { name: /发送/ }).first().click()
    await expect.poll(() => sentEmail).toBe('employee1@sub.example.cn')

    await page.locator('#tab-account').click()
    await expect(page.locator('#pane-account .el-checkbox').first()).toContainText('记住用户名')
  })
})
