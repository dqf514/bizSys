/**
 * 冒烟：列表 → 提交审批 → 审批通过（跨端契约的运行时守卫）。
 *
 * ⚠️ 骨架（需要 `pnpm add -D @playwright/test`）。选择器**必须**在真实环境上校准。
 *
 * 为什么需要它：`vue-tsc` + `pnpm i18n:check` 只能兜住**静态**契约
 * （前端类型 vs 后端 schema、错误码镜像、i18n 键集）。运行时契约
 * （信封拆封、20001 静默续期、权限点隐藏、流程开关决定「提交审批」还是人工直通）
 * 目前**没有任何守卫** —— 前端一路已把 13 类单据加了 `flowEnabled()` 守卫，
 * 但没人验证过它在真实后端上表现正确。
 *
 * 前置：
 *   · 后端 `E2E_CAPTCHA_BYPASS`（见 login.e2e.ts 文件头）或 storageState 方案；
 *   · 合同流程定义已启用（`flow.contract.enabled=1`），否则单据页显示的是历史人工动作，
 *     「提交审批」按钮不存在 —— 这本身也该被断言覆盖（见最后一个用例）。
 */
import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

const ADMIN = process.env.E2E_ADMIN_USER ?? 'admin'
const ADMIN_PWD = process.env.E2E_ADMIN_PASSWORD ?? 'Admin@123456'
const LEADER = process.env.E2E_LEADER_USER ?? 'leader1'
const LEADER_PWD = process.env.E2E_LEADER_PASSWORD ?? 'Test@123456'

/** 带验证码的登录（绕过开关生效后 captchaText 可为空）。 */
async function login(page: Page, user: string, pwd: string): Promise<void> {
  await page.goto('/login')
  await page.getByPlaceholder('请输入账号').fill(user)
  await page.getByPlaceholder('请输入密码').fill(pwd)
  await page.getByPlaceholder('请输入图形验证码').fill(process.env.E2E_CAPTCHA_TEXT ?? '')
  await page.getByRole('button', { name: /登\s*录/ }).click()
  await expect(page).not.toHaveURL(/\/login/)
}

test.describe('审批链路冒烟', () => {
  test.skip(
    !process.env.E2E_CAPTCHA_BYPASS,
    '图形验证码未绕过：需要后端 E2E_CAPTCHA_BYPASS 开关或 storageState 方案',
  )

  test('客户列表能加载（服务端分页 + 状态页签计数）', async ({ page }) => {
    await login(page, ADMIN, ADMIN_PWD)
    await page.goto('/crm/customers')

    // 列表页统一走 ResponsiveTable；桌面态是 el-table
    await expect(page.locator('.el-table')).toBeVisible()
    // 状态页签必须带计数（含 all，且 all 在最左）—— UI 一致性规则
    await expect(page.getByRole('tab').first()).toContainText(/\d/)
  })

  test('合同：保存草稿 → 提交审批 → 领导审批通过', async ({ page }) => {
    await login(page, ADMIN, ADMIN_PWD)
    await page.goto('/contract/contracts')

    // TODO(选择器)：新建入口按实际页面校准
    await page.getByRole('button', { name: /新建|新增/ }).first().click()

    // 表单必填项 —— 名称 / 客户 / 金额（客户走 RemoteSelect）
    await page.getByLabel('合同名称').fill(`E2E 冒烟合同 ${Date.now()}`)
    // TODO(选择器)：CustomerSelect 的下拉项
    await page.getByLabel('客户').click()
    await page.locator('.el-select-dropdown__item').first().click()
    await page.getByLabel('合同金额').fill('1')

    // 页脚必须是两个按钮：左「保存草稿」+ 右「提交审批」
    await expect(page.getByRole('button', { name: '保存草稿' })).toBeVisible()
    await page.getByRole('button', { name: '提交审批' }).click()

    // 提交后单据进入审批中
    await expect(page.getByText('审批中')).toBeVisible()

    // 换领导账号审批
    await login(page, LEADER, LEADER_PWD)
    await page.goto('/approval/todo')
    await expect(page.locator('.el-table')).toBeVisible()
    // TODO(选择器)：定位到刚提交的那条待办并点「同意」
    await page.getByRole('button', { name: '同意' }).first().click()
    // 审批意见：流程定义未配 commentRequired 时可空，配置了则必填
    await page.getByRole('button', { name: /确\s*认|提\s*交/ }).last().click()

    // 回到合同列表，状态应为已通过
    await page.goto('/contract/contracts')
    await expect(page.getByText('已通过').first()).toBeVisible()
  })

  test('流程总开关关闭时只显示「保存草稿」（flowEnabled 守卫）', async ({ page }) => {
    // 需要先把 flow.contract.enabled 置 0（可用 API 或直接改 sys_config），
    // 再断言「提交审批」按钮消失、且**不**出现含糊的「提交」/「保存」。
    test.skip(true, '需要先关闭流程总开关再跑 —— 骨架阶段留空')
    await login(page, ADMIN, ADMIN_PWD)
    await expect(page.getByRole('button', { name: '提交审批' })).toHaveCount(0)
  })
})
