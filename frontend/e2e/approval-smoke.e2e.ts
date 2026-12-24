import { expect, test } from '@playwright/test'
import { loginViaUi } from './auth'

test.describe('审批中心冒烟', () => {
  test('审批中心与状态页签计数加载正常且桌面/移动无横向溢出', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await loginViaUi(page)

    await page.goto('/approval')
    await expect(page.locator('.bs-page').first()).toBeVisible({ timeout: 30_000 })
    await expect(page.locator('.status-tabs').first()).toBeVisible({ timeout: 20_000 })
    const tabs = page.locator('.status-tab')
    if ((await tabs.count()) > 0) {
      await expect(tabs.first()).toContainText(/\d/)
    }
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
    expect(overflow).toBeLessThanOrEqual(0)

    await page.setViewportSize({ width: 390, height: 844 })
    await expect(page.locator('.bs-page').first()).toBeVisible({ timeout: 30_000 })
    const mobileOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    )
    expect(mobileOverflow).toBeLessThanOrEqual(0)
  })
})
