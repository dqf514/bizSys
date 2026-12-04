import { defineConfig, devices } from '@playwright/test'

/**
 * Playwright 冒烟测试配置（**骨架**）。
 *
 * ⚠️ 需要先 `pnpm add -D @playwright/test` 才能真正运行 —— 本轮禁装新 npm 依赖，
 * 所以这里只提供配置与用例骨架，`.github/workflows/ci.yml` 的 e2e job 默认 `if: false`。
 *
 * 为什么用例后缀是 `.e2e.ts` 而不是 `.spec.ts`：
 * `vitest run` 的默认 include 是 `**\/*.{test,spec}.?(c|m)[jt]s?(x)`，
 * 用 `.spec.ts` 会被 `pnpm test` 当成单测跑起来并因缺 `@playwright/test` 直接失败。
 * 这里用 `testMatch` 显式只收 `.e2e.ts`，两边互不干扰。
 */

const baseURL = process.env.E2E_BASE_URL ?? 'http://127.0.0.1:18080'

export default defineConfig({
  testDir: './e2e',
  testMatch: '**/*.e2e.ts',
  // 审批链路是有状态的单据流程，并行会互相抢数据
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL,
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
    actionTimeout: 15_000,
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
})
