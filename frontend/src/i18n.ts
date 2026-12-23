import { createI18n } from 'vue-i18n'

export const LOCALES = ['zh-CN', 'en-US'] as const
export type Locale = (typeof LOCALES)[number]

/**
 * 语言包**按 locale 懒加载**。
 *
 * 旧实现把 52 个 locale JSON（源 488KB）全部静态 import，两种语言一起落进首屏入口 chunk
 * （实测入口 983KB 未压缩），中文用户也要下载整套 en-US。现在每个 locale 的 26 个命名空间
 * JSON 各自是动态 chunk，再由 `vite.config.ts` 的 `manualChunks` 归并成 `locale-zh-CN` /
 * `locale-en-US` 两个包 —— 只下载当前语言那一个。
 *
 * 命名空间由**文件名**推导（`locales/<locale>/<ns>.json` → `messages[ns]`），
 * 不再用手写的 26 个位置参数 `pack()`：相邻参数互换会静默把 JSON 挂到错误的命名空间上。
 */
type NamespaceLoader = () => Promise<{ default: Record<string, unknown> }>
const localeModules = import.meta.glob('./locales/*/*.json') as Record<string, NamespaceLoader>

function namespaceOf(path: string): string {
  return path.slice(path.lastIndexOf('/') + 1).replace(/\.json$/, '')
}

const cache = new Map<Locale, Record<string, unknown>>()

/** 拉取并缓存某个 locale 的全部命名空间（重复调用命中缓存） */
export async function loadLocaleMessages(locale: Locale): Promise<Record<string, unknown>> {
  const hit = cache.get(locale)
  if (hit) return hit
  const prefix = `./locales/${locale}/`
  const entries = Object.entries(localeModules).filter(([path]) => path.startsWith(prefix))
  const loaded = await Promise.all(
    entries.map(async ([path, load]) => [namespaceOf(path), (await load()).default] as const),
  )
  // 代码统一用 `common.xxx` / `menu.xxx` 等命名空间引用，命名空间即文件名
  const messages = Object.fromEntries(loaded)
  cache.set(locale, messages)
  return messages
}

export function detectLocale(): Locale {
  const saved = localStorage.getItem('bs.locale')
  if (saved === 'zh-CN' || saved === 'en-US') return saved
  return navigator.language.startsWith('zh') ? 'zh-CN' : 'en-US'
}

const initialLocale = detectLocale()

// messages 先给空壳：模块级 `i18n.global.t(...)`（http.ts / portalHttp.ts 的错误提示）
// 在语言包到位前也不会抛错，只是回落成 key；`setupI18n()` 在 main.ts 挂载前补齐。
/**
 * ⚠️ **6 个命名空间的历史遗留双层嵌套** —— 写 `t()` 之前先看这里。
 *
 * 以下 6 个 locale JSON 的**根**本身就是 `<域名>`，所以运行时键是 `<域>.<域>.*`：
 *
 * | 文件 | 运行时键前缀 | 实测调用点 |
 * | --- | --- | --- |
 * | `portal.json` | `portal.portal.*` | 321 |
 * | `task.json` | `task.task.*` | 190 |
 * | `approval.json` | `approval.approval.*` | 120 |
 * | `contract.json` | `contract.contract.*` | 96 |
 * | `report.json` | `report.report.*` | 77 |
 * | `asset.json` | `asset.asset.*` | 57 |
 *
 * 合计约 861 处。**只有 `portal` 在 CLAUDE.md 里有说明** —— 新人照文档写
 * `approval.timeline` 必然取不到值（静默回落成 key，生产关闭 `missingWarn`、开发开启）。
 *
 * 其余 20 个域是「域名即根」（`visitor.json` → `visitor.visit.*`，
 * `common.json` → `common.action.*`）。**新键请按「域名即根」写**，不要跟进这 6 个。
 *
 * 「同值多键」的去重（652 个簇 / 2061 键 / 42%）本轮**不做** —— 风险高、收益低，
 * 需要先有按域的键使用率统计。
 */
const i18n = createI18n({
  legacy: false,
  locale: initialLocale,
  fallbackLocale: 'zh-CN',
  messages: { 'zh-CN': {}, 'en-US': {} },
  // 关掉告警是首屏性能取舍（语言包懒加载，mount 前必然缺键）。
  // 生产关闭 missingWarn 避免控制台刷屏；开发开启以便写错的 key 立即暴露。
  // 键完整性仍由 `scripts/i18n-check.mjs` 静态兜底（同时校验中英键集与「值非空」）。
  missingWarn: import.meta.env.DEV,
  fallbackWarn: false,
})

export default i18n

/** 挂载前调用：把当前语言的命名空间塞进 i18n，避免首屏渲染出裸 key */
export async function setupI18n(): Promise<void> {
  i18n.global.setLocaleMessage(initialLocale, await loadLocaleMessages(initialLocale))
}

/** 切换语言（首次切换会按需拉取该语言包） */
export async function setLocale(locale: Locale): Promise<void> {
  if (!cache.has(locale)) {
    i18n.global.setLocaleMessage(locale, await loadLocaleMessages(locale))
  }
  i18n.global.locale.value = locale
  localStorage.setItem('bs.locale', locale)
  document.documentElement.setAttribute('lang', locale === 'zh-CN' ? 'zh-CN' : 'en-US')
}
