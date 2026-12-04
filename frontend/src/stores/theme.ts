import { defineStore } from 'pinia'
import { ref, watch } from 'vue'
import { updatePrefs } from '@/api/auth'
import { getAccessToken } from '@/api/http'
import { setLocale, type Locale } from '@/i18n'
import elZhCn from 'element-plus/dist/locale/zh-cn.mjs'
import elEn from 'element-plus/dist/locale/en.mjs'
import { computed } from 'vue'

export type ThemeMode = 'light' | 'dark' | 'brand-smvic'
export type Density = 'comfortable' | 'compact'
export type Accent = 'blue' | 'green' | 'purple' | 'orange' | 'cyan' | 'red'

export const ACCENTS: Accent[] = ['blue', 'green', 'purple', 'orange', 'cyan', 'red']

function readKey<T extends string>(key: string, fallback: T, allowed: readonly T[]): T {
  const v = localStorage.getItem(key)
  return (allowed as readonly string[]).includes(v ?? '') ? (v as T) : fallback
}

export const useThemeStore = defineStore('theme', () => {
  const theme = ref<ThemeMode>(
    readKey('bs.theme', 'light', ['light', 'dark', 'brand-smvic'] as const),
  )
  const density = ref<Density>(
    readKey('bs.density', 'comfortable', ['comfortable', 'compact'] as const),
  )
  const accent = ref<Accent>(readKey('bs.accent', 'blue', ACCENTS as unknown as readonly Accent[]))
  const locale = ref<Locale>(readKey('bs.locale', 'zh-CN', ['zh-CN', 'en-US'] as const))

  const elementLocale = computed(() => (locale.value === 'en-US' ? elEn : elZhCn))

  function applyToDocument() {
    const root = document.documentElement
    root.setAttribute('data-theme', theme.value)
    root.setAttribute('data-density', density.value)
    root.setAttribute('data-accent', accent.value)
    root.classList.toggle('dark', theme.value === 'dark')
  }

  function persistLocal() {
    localStorage.setItem('bs.theme', theme.value)
    localStorage.setItem('bs.density', density.value)
    localStorage.setItem('bs.accent', accent.value)
    localStorage.setItem('bs.locale', locale.value)
  }

  function persistServer() {
    // 未登录（门户/登录页等公开页）不同步服务端偏好，避免 401 被拦截器重定向
    if (!getAccessToken()) return
    void updatePrefs({
      theme: theme.value,
      density: density.value,
      accent: accent.value,
      locale: locale.value,
    }).catch(() => {
      /* prefs sync optional */
    })
  }

  function toggleTheme() {
    theme.value = theme.value === 'dark' ? 'light' : 'dark'
  }

  function setTheme(next: ThemeMode) {
    theme.value = next
  }

  function setDensity(next: Density) {
    density.value = next
  }

  function setAccent(next: Accent) {
    accent.value = next
  }

  function setAppLocale(next: Locale) {
    const prev = locale.value
    locale.value = next
    // 语言包按需加载：首次切换会拉一次 chunk，失败时回退到原语言
    void setLocale(next).catch(() => {
      locale.value = prev
    })
    persistLocal()
    persistServer()
  }

  /**
   * 上次从**服务端**读到的三元组快照。
   *
   * `applyFromPrefs` 是「读服务端偏好」，不该因为读而回写（每次 `fetchMe()` 都多一次
   * `PUT /auth/prefs`）。watch 里用它区分「用户刚改的」与「服务端刚下发的」。
   */
  let serverSnapshot = ''
  function snapshot() {
    return `${theme.value}|${density.value}|${accent.value}`
  }

  function applyFromPrefs(prefs: Record<string, unknown> | undefined | null) {
    if (!prefs) return
    if (typeof prefs.theme === 'string') {
      theme.value = (['light', 'dark', 'brand-smvic'] as const).includes(prefs.theme as ThemeMode)
        ? (prefs.theme as ThemeMode)
        : theme.value
    }
    if (typeof prefs.density === 'string') {
      density.value = (['comfortable', 'compact'] as const).includes(prefs.density as Density)
        ? (prefs.density as Density)
        : density.value
    }
    if (typeof prefs.accent === 'string') {
      accent.value = (ACCENTS as unknown as string[]).includes(prefs.accent)
        ? (prefs.accent as Accent)
        : accent.value
    }
    if (typeof prefs.locale === 'string') {
      const next: Locale = prefs.locale === 'en-US' ? 'en-US' : 'zh-CN'
      if (next !== locale.value) {
        locale.value = next
        // 只切语言，不回写 prefs（applyFromPrefs 是「读服务端偏好」，不该产生写操作）
        void setLocale(next)
      }
    }
    // **只改状态**：applyToDocument / persistLocal 统一由下面的 watch 负责。
    // 旧实现在这里自己调一遍、watch 再调一遍 —— 每次 fetchMe() 都重复写 DOM 与 localStorage。
    serverSnapshot = snapshot()
  }

  /**
   * 从 localStorage 重新读一遍（**跨标签同步**用）。
   *
   * 另一个标签改了主题 / 语言，本标签只收到 `storage` 事件；这里把状态对齐过来，
   * 副作用同样交给 watch（`serverSnapshot` 置空 → 会回写服务端，保持两个标签一致）。
   */
  function syncFromStorage() {
    theme.value = readKey('bs.theme', theme.value, ['light', 'dark', 'brand-smvic'] as const)
    density.value = readKey('bs.density', density.value, ['comfortable', 'compact'] as const)
    accent.value = readKey('bs.accent', accent.value, ACCENTS as unknown as readonly Accent[])
    const nextLocale = readKey('bs.locale', locale.value, ['zh-CN', 'en-US'] as const)
    if (nextLocale !== locale.value) {
      locale.value = nextLocale
      void setLocale(nextLocale)
    }
    serverSnapshot = ''
  }

  watch([theme, density, accent], () => {
    applyToDocument()
    persistLocal()
    // 与服务端刚下发的偏好一致 → 这次变化是「读」带出来的，不回写服务端
    if (snapshot() === serverSnapshot) return
    persistServer()
  })

  return {
    theme,
    density,
    accent,
    locale,
    elementLocale,
    applyToDocument,
    toggleTheme,
    setTheme,
    setDensity,
    setAccent,
    setAppLocale,
    applyFromPrefs,
    syncFromStorage,
  }
})
