import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import * as authApi from '@/api/auth'
import type { MenuNode } from '@/api/types'

export interface Shortcut {
  path: string
  color: string
}

export interface ResolvedShortcut extends Shortcut {
  title: string
}

/**
 * 收藏夹上限。0.41.0 起标签栏上方的 `ShortcutBar` 与侧栏「我的常用」**共用这一份数据**
 * （prefs key 仍是 `navShortcuts`，CSV `path:color`），所以上限从 12 提到 20 ——
 * 后端 `sys_user_pref.pref_value` 已同步扩到 `VARCHAR(1024)`。
 */
export const MAX_SHORTCUTS = 20
export const SHORTCUT_PALETTE = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h']
const DEFAULT_COLOR = 'a'
// sentinel for "user removed every shortcut" — distinguishes from "never customized"
const EMPTY_CSV = '-'

export function findMenuNodeByPath(nodes: MenuNode[], path: string): MenuNode | null {
  for (const node of nodes) {
    if (node.menuType === 'menu' && node.path === path) return node
    const hit = node.children?.length ? findMenuNodeByPath(node.children, path) : null
    if (hit) return hit
  }
  return null
}

/**
 * Shared page-title resolution: menu node first (re-resolves on locale switch
 * since `t` is reactive), route meta titleKey/title as fallback.
 * Returns the raw path when nothing matches — callers treat that as "no title".
 */
export function usePageTitle() {
  const router = useRouter()
  const auth = useAuthStore()
  const { t } = useI18n()

  return (path: string): string => {
    const node = findMenuNodeByPath(auth.menus, path)
    if (node) return node.titleKey ? t(node.titleKey) : node.name
    const meta = router.resolve(path).meta
    const titleKey = meta?.titleKey as string | undefined
    if (titleKey) return t(titleKey)
    return (meta?.title as string) || path
  }
}

/** routes that may be pinned as shortcuts / shown in document.title (login, redirect, NotFound excluded) */
export function isPageRoute(route: { name: unknown; meta?: { tabless?: unknown }; path: string }) {
  return route.name !== 'NotFound' && !route.meta?.tabless && !route.path.startsWith('/login')
}

/**
 * Shared shortcut-bar state. All state derives from `auth.user.prefs.navShortcuts`
 * (the pinia auth store is a singleton), so every caller — ShortcutBar chips,
 * TopBar star button — stays in sync reactively.
 */
export function useShortcuts() {
  const route = useRoute()
  const auth = useAuthStore()
  const { t } = useI18n()
  const titleFor = usePageTitle()

  function parseCsv(csv: string): Shortcut[] {
    return csv
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
      .map((pair) => {
        const idx = pair.lastIndexOf(':')
        const path = idx > 0 ? pair.slice(0, idx) : pair
        const color = idx > 0 ? pair.slice(idx + 1) : DEFAULT_COLOR
        return { path, color: SHORTCUT_PALETTE.includes(color) ? color : DEFAULT_COLOR }
      })
      .filter((s) => s.path.startsWith('/'))
      .slice(0, MAX_SHORTCUTS)
  }

  const savedCsv = computed(() => {
    const raw = auth.user?.prefs?.navShortcuts
    return typeof raw === 'string' ? raw : undefined
  })

  /** in-memory defaults until the user customizes once */
  function seedDefaults(): Shortcut[] {
    const seeds: Shortcut[] = []
    for (const path of ['/workbench', '/approval']) {
      if (findMenuNodeByPath(auth.menus, path)) seeds.push({ path, color: DEFAULT_COLOR })
    }
    return seeds
  }

  /**
   * 角色导航预设播种（0.41.0）：`/auth/me` 的 `navPreset.favorites` 已在服务端按
   * **该用户可见菜单**过滤过，这里再按本地菜单树兜一层（菜单未加载完时不播种）。
   * 只在用户**从未自定义过**（`savedCsv === undefined`）时生效 —— 一旦手动改过，
   * 个人收藏夹就是唯一真相源，角色预设不再覆盖。
   */
  function seedFromPreset(): Shortcut[] {
    const favorites = auth.user?.navPreset?.favorites ?? []
    const seeds: Shortcut[] = []
    for (const path of favorites) {
      if (seeds.length >= MAX_SHORTCUTS) break
      if (!path || seeds.some((s) => s.path === path)) continue
      if (findMenuNodeByPath(auth.menus, path)) seeds.push({ path, color: DEFAULT_COLOR })
    }
    return seeds
  }

  const shortcuts = computed<ResolvedShortcut[]>(() => {
    const raw = savedCsv.value
    let list: Shortcut[]
    if (raw !== undefined) list = parseCsv(raw)
    else {
      const preset = seedFromPreset()
      list = preset.length ? preset : seedDefaults()
    }
    return list.map((s) => ({ ...s, title: titleFor(s.path) }))
  })

  function persist(list: Shortcut[]) {
    const csv = list.length ? list.map((s) => `${s.path}:${s.color}`).join(',') : EMPTY_CSV
    if (auth.user) auth.user.prefs = { ...(auth.user.prefs ?? {}), navShortcuts: csv }
    authApi.updatePrefs({ navShortcuts: csv }).catch(() => {
      /* keep local state; server sync best-effort */
    })
  }

  function mutate(fn: (list: Shortcut[]) => void) {
    const list = shortcuts.value.map(({ path, color }) => ({ path, color }))
    fn(list)
    persist(list.slice(0, MAX_SHORTCUTS))
  }

  /** pages that may be pinned as shortcuts (login / redirect / NotFound excluded) */
  const isEligible = computed(() => isPageRoute(route))

  const isFavorite = computed(() => shortcuts.value.some((s) => s.path === route.path))

  const canAdd = computed(
    () => isEligible.value && !isFavorite.value && shortcuts.value.length < MAX_SHORTCUTS,
  )

  function add(path: string, color = DEFAULT_COLOR) {
    if (shortcuts.value.length >= MAX_SHORTCUTS) {
      ElMessage.warning(t('common.shortcut.limitTip'))
      return
    }
    if (shortcuts.value.some((s) => s.path === path)) return
    mutate((list) => {
      list.push({ path, color })
    })
  }

  function addCurrent() {
    if (!canAdd.value) return
    add(route.path)
  }

  function remove(path: string) {
    mutate((list) => {
      const i = list.findIndex((s) => s.path === path)
      if (i >= 0) list.splice(i, 1)
    })
  }

  function toggleFavorite() {
    if (!isEligible.value) return
    if (isFavorite.value) remove(route.path)
    else add(route.path)
  }

  /** 任意路径是否已收藏（侧栏菜单项的 hover 星标用，不依赖当前路由） */
  function isFavoritePath(path: string) {
    return shortcuts.value.some((s) => s.path === path)
  }

  /** 收藏 / 取消收藏任意菜单页（侧栏 hover 星标；上限提示走 `common.shortcut.limitTip`） */
  function togglePath(path: string) {
    if (!path) return
    if (isFavoritePath(path)) remove(path)
    else add(path)
  }

  function setColor(path: string, color: string) {
    mutate((list) => {
      const target = list.find((s) => s.path === path)
      if (target) target.color = color
    })
  }

  function reorder(from: number, to: number) {
    if (from < 0 || from === to) return
    mutate((list) => {
      const [item] = list.splice(from, 1)
      if (item) list.splice(to, 0, item)
    })
  }

  return {
    shortcuts,
    isEligible,
    isFavorite,
    canAdd,
    addCurrent,
    remove,
    toggleFavorite,
    isFavoritePath,
    togglePath,
    setColor,
    reorder,
  }
}
