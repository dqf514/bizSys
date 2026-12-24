import { expect, test } from '@playwright/test'
import { loginViaUi } from './auth'

test.describe('UI/UX 与业务回归', () => {
  test('往来单位新增：单位类型与供应分类均为可多选复选框', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await loginViaUi(page)
    await page.goto('/crm/customers')
    await expect(page.locator('.bs-page').first()).toBeVisible({ timeout: 30_000 })

    await page.getByRole('button', { name: '新增往来单位' }).first().click()
    const dialog = page.locator('.el-dialog:visible').last()
    await expect(dialog).toBeVisible()

    const typeItem = dialog.locator('.el-form-item', { hasText: '单位类型' }).first()
    await expect(typeItem.locator('.el-checkbox-group')).toBeVisible()
    const typeBoxes = typeItem.locator('.el-checkbox')
    await expect(typeBoxes).toHaveCount(2)
    for (let i = 0; i < 2; i += 1) {
      const box = typeBoxes.nth(i)
      if (!(await box.evaluate((el) => el.classList.contains('is-checked')))) {
        await box.click()
      }
    }
    await expect(typeBoxes.nth(0)).toHaveClass(/is-checked/)
    await expect(typeBoxes.nth(1)).toHaveClass(/is-checked/)

    const catItem = dialog.locator('.el-form-item', { hasText: '供应分类' }).first()
    await expect(catItem.locator('.el-checkbox-group')).toBeVisible()
    const catBoxes = catItem.locator('.el-checkbox')
    expect(await catBoxes.count()).toBeGreaterThanOrEqual(4)
    for (const idx of [0, 1]) {
      const box = catBoxes.nth(idx)
      if (!(await box.evaluate((el) => el.classList.contains('is-checked')))) {
        await box.click()
      }
    }
    await expect(catBoxes.nth(0)).toHaveClass(/is-checked/)
    await expect(catBoxes.nth(1)).toHaveClass(/is-checked/)

    // 表单已修改 → 点取消触发未保存确认弹窗 → 选「放弃修改」关闭
    await dialog.locator('.el-dialog__footer').getByRole('button', { name: '取消' }).click()
    const msgBox = page.locator('.el-message-box:visible')
    await expect(msgBox).toBeVisible()
    await expect(msgBox).toContainText('未保存')
    await msgBox.getByRole('button', { name: '放弃修改' }).click()
    await expect(dialog).toBeHidden()
  })

  test('表单设计器：设计态表单禁用、添加并选中字段后右侧即时显示属性可编辑', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await loginViaUi(page)
    await page.goto('/admin/flowdefs')
    await expect(page.locator('.bs-page').first()).toBeVisible({ timeout: 30_000 })

    await page.locator('.status-tab', { hasText: 'OA 表单' }).click()
    await expect(page.locator('.status-tab.active', { hasText: 'OA 表单' })).toBeVisible()

    await page.getByRole('button', { name: '新建表单' }).first().click()
    const dialog = page.locator('.el-dialog:visible').last()
    await expect(dialog.locator('.ofd-canvas')).toBeVisible({ timeout: 30_000 })

    const tile = dialog.locator('.palette-tile').nth(1)
    await tile.click()

    const items = dialog.locator('.ofd-canvas .fr-item:has(.el-form-item__label)')
    await expect(items.first()).toHaveClass(/fr-active/)
    const propsPanel = dialog.locator('.ofd-props-scroll')
    await expect(propsPanel).toBeVisible()

    const labelInput = propsPanel.locator('.el-form-item', { hasText: '字段名' }).first().locator('input').first()
    await expect(labelInput).not.toHaveValue('')

    const newLabel = `E2E标签${Date.now().toString().slice(-6)}`
    await labelInput.fill(newLabel)
    await expect(dialog.locator('.ofd-canvas .fr-item.fr-active .el-form-item__label').first()).toContainText(newLabel)

    const formInput = dialog.locator('.ofd-canvas .fr-item.fr-active :is(input, textarea)').first()
    await expect(formInput).toBeDisabled()
  })
  test('列表支持列顺序调整、恢复默认与保存筛选方案', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await loginViaUi(page)
    await page.goto('/crm/customers')
    await expect(page.locator('.bs-page').first()).toBeVisible({ timeout: 30_000 })
    await page.waitForLoadState('networkidle', { timeout: 30_000 })

    const headers = page.locator('.el-table__header-wrapper th .cell')
    await expect(page.locator('.el-table__header-wrapper th .cell').first()).not.toHaveText('')

    // 管理员偏好跨次运行保留：先把已有列配置恢复默认，保证本用例可重复执行且结束时环境干净
    await page.locator('button[aria-label="列设置"]').first().click()
    let colPop = page.locator('.column-settings-popper:visible').last()
    await expect(colPop).toBeVisible()
    const preReset = colPop.getByRole('button', { name: '恢复默认' })
    if (await preReset.isEnabled()) {
      await preReset.click()
    }
    await page.keyboard.press('Escape')
    await page.locator('button[aria-label="列设置"]').first().click()
    colPop = page.locator('.column-settings-popper:visible').last()
    await expect(colPop).toBeVisible()

    const before = await headers.allInnerTexts()
    expect(before.length).toBeGreaterThan(2)
    await colPop.locator('.col-settings-row').nth(0).locator('.col-settings-move button').nth(1).click()
    const moved = await headers.allInnerTexts()
    expect(moved).not.toEqual(before)

    await colPop.getByRole('button', { name: '恢复默认' }).click()
    const reset = await headers.allInnerTexts()
    expect(reset).toEqual(before)
    await page.keyboard.press('Escape')

    const kwInput = page.locator('.search-item input').first()
    await kwInput.fill('E2E预设关键词123')
    await page.locator('.preset-trigger').first().click()
    const pop = page.locator('.el-popover:visible').last()
    await expect(pop.locator('.preset-save-row input')).toBeVisible()
    await pop.locator('.preset-save-row input').fill('E2E常用视图')
    await pop.locator('.preset-save-row button').click()
    await expect(pop.locator('.preset-apply', { hasText: 'E2E常用视图' })).toBeVisible()

    await page.keyboard.press('Escape')
    await kwInput.fill('')
    await expect(kwInput).toHaveValue('')

    await page.locator('.preset-trigger').first().click()
    await page.locator('.el-popover:visible').last().locator('.preset-apply', { hasText: 'E2E常用视图' }).click()
    await expect(kwInput).toHaveValue('E2E预设关键词123')
  })
  test('客户端下载入口位于登录页右上角与侧栏系统指南正下方', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto('/login')
    const entry = page.locator('.client-download-entry')
    await expect(entry).toBeVisible({ timeout: 30_000 })
    await expect(entry).toHaveText('客户端下载')
    await expect(entry).toHaveAttribute('href', 'https://github.com/dqf514/bizSys/releases/download/desktop-latest/bizSys-Client-Setup.exe')

    await loginViaUi(page)
    await page.locator('.nav-client-btn').waitFor({ timeout: 30_000 })
    const nextOk = await page.locator('button[aria-label="系统指南"]').evaluate(
      (el) => el.nextElementSibling?.classList.contains('nav-client-btn'),
    )
    expect(nextOk).toBe(true)

    await page.evaluate(() => {
      window.open = () => null
    })
    await page.locator('.nav-client-btn').click()
  })
})
