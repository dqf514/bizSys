import { expect, test, type Page } from '@playwright/test'
import { loginViaUi } from './auth'

async function cancelDialogCleanly(page: Page) {
  const dialog = page.locator('.el-dialog:visible').last()
  await dialog.getByRole('button', { name: '取消' }).last().click()
  const msgBox = page.locator('.el-message-box:visible')
  if (await msgBox.isVisible({ timeout: 1500 }).catch(() => false)) {
    await msgBox.locator('.el-button--primary').first().click()
  }
}

test.describe('UI/UX 与业务回归', () => {
  test('往来单位编辑：单位类型与供应分类均为可多选复选框', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await loginViaUi(page)
    await page.goto('/crm/customers')
    await expect(page.locator('.el-table__body tr').first()).toBeVisible({ timeout: 30_000 })

    await page.locator('.el-table__body tr').first().locator('button[aria-label="编辑"]').first().click()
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

    await cancelDialogCleanly(page)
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
})
