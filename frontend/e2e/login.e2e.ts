/**
 * 冒烟：登录 → 打开列表。
 *
 * ⚠️ 骨架（需要 `pnpm add -D @playwright/test`）。选择器与流程**必须**在真实环境上
 * 校准一次再合并 —— 这里的定位符是按 `Login.vue` 现有结构写的占位。
 *
 * 已知阻塞项：登录需要**图形验证码**。后端测试用 `conftest.captcha_fields()`
 * 直接从 Redis 读答案绕过，E2E 在 Node 侧没有 Redis 客户端。
 * 三个可选解法（按推荐度）：
 *   1. 后端加 `E2E_CAPTCHA_BYPASS=1` 环境开关（仅 `ENV != prod` 时生效）——
 *      最干净，但要改 `backend/app/modules/auth/`（不在本轮清单内）；
 *   2. 起一个 Playwright `setup` project，用 `storageState` 复用已登录会话；
 *   3. 测试环境把验证码换成可读的算术题。
 * 在解决之前，本用例在 CI 里应保持 `test.skip`。
 */
import { expect, test } from '@playwright/test'

const ADMIN = process.env.E2E_ADMIN_USER ?? 'admin'
const PASSWORD = process.env.E2E_ADMIN_PASSWORD ?? 'Admin@123456'

test.describe('登录冒烟', () => {
  test.skip(
    !process.env.E2E_CAPTCHA_BYPASS,
    '图形验证码未绕过：需要后端 E2E_CAPTCHA_BYPASS 开关或 storageState 方案（见文件头注释）',
  )

  test('管理员登录后进入工作台', async ({ page }) => {
    await page.goto('/login')

    await page.getByPlaceholder('请输入账号').fill(ADMIN)
    await page.getByPlaceholder('请输入密码').fill(PASSWORD)
    // TODO(选择器)：图形验证码输入框是「请输入图形验证码」，
    // 绕过开关生效后这里可能不需要填 —— 校准后删掉这一行。
    await page.getByPlaceholder('请输入图形验证码').fill(process.env.E2E_CAPTCHA_TEXT ?? '')

    await page.getByRole('button', { name: /登\s*录/ }).click()

    // 登录成功后路由离开 /login（动态路由注册后会重定向到同一路径）
    await expect(page).not.toHaveURL(/\/login/)
    // 工作台 / 侧边导航可见即认为登录成功
    await expect(page.locator('.side-nav')).toBeVisible()
  })
})
