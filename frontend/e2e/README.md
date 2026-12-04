# E2E 冒烟测试（骨架）

> **当前状态：骨架，不能跑。** 需要先装依赖：
>
> ```bash
> cd frontend
> pnpm add -D @playwright/test
> pnpm exec playwright install --with-deps chromium
> ```
>
> 本轮禁装新 npm 依赖，所以只提供配置与用例骨架；
> `.github/workflows/ci.yml` 里的 `e2e` job 默认 `if: false`，不会阻塞 CI。

## 覆盖什么

跨端**运行时**契约 —— 目前只有 `vue-tsc` + `pnpm i18n:check` 两个**静态**检查兜底：

| 缺口 | 冒烟用例 |
| --- | --- |
| 响应信封拆封 / 20001 静默续期 | 登录后任意列表页能加载 |
| 服务端分页 + 状态页签计数 | `approval-smoke.e2e.ts` 第一个用例 |
| `useFlowCapability().flowEnabled()` 决定「提交审批」还是历史人工动作 | 第三个用例（流程总开关关闭时只显示「保存草稿」） |
| 「保存草稿 / 提交审批」两按钮页脚 | 第二个用例 |
| 审批链路端到端（提交 → 待办 → 同意 → 状态回写） | 第二个用例 |

## 为什么文件后缀是 `.e2e.ts`

`vitest run` 的默认 include 是 `**/*.{test,spec}.?(c|m)[jt]s?(x)`。
如果这里用 `.spec.ts`，`pnpm test` 会把 E2E 当成单测跑起来，
并因缺 `@playwright/test` 直接失败。`playwright.config.ts` 里用
`testMatch: '**/*.e2e.ts'` 显式只收这个后缀，两边互不干扰。

## 已知阻塞项

### 1. 图形验证码（必须先解决）

登录要图形验证码。后端测试用 `conftest.captcha_fields()` 直接从 Redis 读答案绕过，
E2E 在 Node 侧没有 Redis 客户端。三个解法，按推荐度：

1. **后端加 `E2E_CAPTCHA_BYPASS` 环境开关**（仅 `ENV != prod` 时生效）—— 最干净，
   但要改 `backend/app/modules/auth/`（不在本轮清单内，已写进报告）；
2. 起一个 Playwright `setup` project 登录一次，用 `storageState` 复用会话；
3. 测试环境把验证码换成可读的算术题。

在解决之前，用例里的 `test.skip(!process.env.E2E_CAPTCHA_BYPASS, ...)` 会让它们全部跳过。

### 2. 选择器需要校准

用例里的定位符（`getByPlaceholder('请输入账号')`、`getByLabel('合同名称')` 等）
是按 `Login.vue` 现有结构与 i18n 文案写的**占位**。合并前必须在真实环境上跑一遍并修正。
建议后续给关键元素加 `data-testid`，把 E2E 与 i18n 文案解耦（否则改文案就会红）。

### 3. 流程定义必须启用

第二个用例依赖合同流程定义已启用（`flow.contract.enabled=1`）。
未配置启用的流程定义会「按人工审核口径直通」，单据页上**没有**「提交审批」按钮 ——
这本身也是第三个用例要断言的行为。

## 运行

```bash
cd frontend
E2E_BASE_URL=http://127.0.0.1:18080 \
E2E_CAPTCHA_BYPASS=1 \
E2E_ADMIN_USER=admin E2E_ADMIN_PASSWORD='Admin@123456' \
E2E_LEADER_USER=leader1 E2E_LEADER_PASSWORD='Test@123456' \
pnpm exec playwright test
```

> 建议把 `frontend/playwright-report/` 与 `frontend/test-results/` 加进 `.gitignore`
> （`.gitignore` 不在本轮清单内）。
