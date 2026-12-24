import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useNavZones } from './useNavZones'
import { readVisits, recordVisit, sortVisits } from './navVisits'
import type { VisitMap } from './navVisits'
import type { MenuNode } from '@/api/types'

// 访问记录单独成文件（guards.ts 只记路径，不拖检索依赖）；这里重新导出保持单一入口
export { NAV_VISITS_KEY, readVisits, recordVisit, sortVisits } from './navVisits'
export type { VisitMap, VisitStat } from './navVisits'

/**
 * 导航检索（0.40.0）。
 *
 * 背景：侧栏此前**没有任何搜索框**，唯一入口是 Ctrl+K 命令面板，且匹配只按
 * 「标题 / 路径 / 分区名」子串 —— 员工记不住 122 个页面的中文全名，也没法用拼音首字母
 * （`kh` → 客户合同）。同名概念（报价 / 客户 / 物料）散在不同分区时更是无从分辨。
 *
 * 这里把「索引 + 匹配 + 排序」抽成纯函数（便于单测），拼音由 `pinyin-pro` 提供：
 * - `full`  = 全拼（`客户合同` → `kehuhetong`）
 * - `first` = 首字母（`客户合同` → `khht`）
 * - `aliases` = i18n 里的别名（`nav.alias.<MenuName>`，逗号分隔）—— 只做**消歧**，
 *   不改菜单结构、不动权限码挂载。
 *
 * 访问频次只落 `localStorage`（`bs.navVisits`），**不进后端**：它只影响排序，
 * 丢了不影响功能；也避免给「谁常用哪一页」建第二份真相。
 */

/**
 * `pinyin-pro` 词典体积约 200KB，静态引入会把 AppShell 外壳 chunk 撑到 ~376KB。
 * 改为后台异步预载：词典就绪前先用标题/别名/路径子串匹配，就绪后自动重算索引补上拼音匹配。
 */
type PinyinConverter = (text: string, options: { toneType: 'none'; type: 'array' }) => string[]

let pinyinConverter: PinyinConverter | null = null
let pinyinPromise: Promise<void> | null = null

export function preloadNavPinyin(): Promise<void> {
  if (!pinyinPromise) {
    pinyinPromise = import('pinyin-pro').then((mod) => {
      pinyinConverter = mod.pinyin as unknown as PinyinConverter
    })
  }
  return pinyinPromise
}

/** 拼音缓存：同一标题只算一次（仅在词典就绪后写入，避免缓存空拼音） */
const pinyinCache = new Map<string, { full: string; first: string }>()

export interface NavEntry {
  node: MenuNode
  /** 所属分区标题（顶层独立菜单为空串） */
  zone: string
}

export interface NavIndexItem {
  id: number
  name: string
  title: string
  zone: string
  path: string
  aliases: string[]
  /** 全拼（去空格、小写） */
  full: string
  /** 首字母（去空格、小写） */
  first: string
}

/** 收集节点下的全部可见叶子菜单（递归目录） */
export function collectLeaves(node: MenuNode, out: MenuNode[] = []): MenuNode[] {
  for (const c of node.children ?? []) {
    if (c.visible === 0) continue
    if (c.menuType === 'menu') out.push(c)
    else if (c.menuType === 'dir') collectLeaves(c, out)
  }
  return out
}

/** 菜单条目（顶层独立菜单 + 各业务区 + 系统管理区），带所属分区标题 */
export function collectNavEntries(
  topMenus: MenuNode[],
  zones: MenuNode[],
  systemZone: MenuNode | null,
  titleOf: (n: MenuNode) => string,
): NavEntry[] {
  const out: NavEntry[] = []
  for (const n of topMenus) out.push({ node: n, zone: '' })
  for (const zone of zones) {
    const title = titleOf(zone)
    for (const leaf of collectLeaves(zone)) out.push({ node: leaf, zone: title })
  }
  if (systemZone) {
    const title = titleOf(systemZone)
    for (const leaf of collectLeaves(systemZone)) out.push({ node: leaf, zone: title })
  }
  return out
}

function pinyinOf(text: string): { full: string; first: string } {
  const hit = pinyinCache.get(text)
  if (hit) return hit
  if (!pinyinConverter) return { full: '', first: '' }
  const arr = pinyinConverter(text, { toneType: 'none', type: 'array' })
  const full = arr
    .join('')
    .toLowerCase()
    .replace(/\s+/g, '')
  const first = arr
    .map((s) => s.charAt(0))
    .join('')
    .toLowerCase()
    .replace(/\s+/g, '')
  const value = { full, first }
  pinyinCache.set(text, value)
  return value
}

/** 建索引：标题 / 分区 / 路径 / 别名 + 全拼 + 首字母 */
export function buildNavIndex(
  entries: NavEntry[],
  titleOf: (n: MenuNode) => string,
  aliasOf: (name: string) => string[],
): NavIndexItem[] {
  return entries
    .filter((e) => !!e.node.path)
    .map((e) => {
      const title = titleOf(e.node)
      const { full, first } = pinyinOf(title)
      return {
        id: e.node.id,
        name: e.node.name,
        title,
        zone: e.zone,
        path: e.node.path,
        aliases: aliasOf(e.node.name),
        full,
        first,
      }
    })
}

/**
 * 命中评分（0 = 不命中）。顺序即优先级：
 * 标题精确 > 标题前缀 > 标题子串 > 别名精确 > 别名子串 > 全拼前缀 > 全拼子串 > 首字母前缀 > 首字母子串 > 路径 > 分区名。
 *
 * 分区名分数最低是刻意的：搜「模型中心」仍会列出该区页面（保留既有行为），
 * 但绝不会压过真正同名 / 同别名的页面。
 */
export function scoreNavItem(item: NavIndexItem, rawKw: string): number {
  const kw = rawKw.trim().toLowerCase()
  if (!kw) return 1
  const title = item.title.toLowerCase()
  const zone = item.zone.toLowerCase()
  const path = item.path.toLowerCase()

  let best = 0
  if (title === kw) best = 100
  else if (title.startsWith(kw)) best = 90
  else if (title.includes(kw)) best = 80

  for (const alias of item.aliases) {
    const a = alias.toLowerCase()
    if (a === kw) best = Math.max(best, 78)
    else if (a.includes(kw)) best = Math.max(best, 70)
  }

  if (item.full.startsWith(kw)) best = Math.max(best, 60)
  else if (item.full.includes(kw)) best = Math.max(best, 50)

  if (item.first.startsWith(kw)) best = Math.max(best, 40)
  else if (item.first.includes(kw)) best = Math.max(best, 30)

  if (path.includes(kw)) best = Math.max(best, 20)
  if (zone && zone.includes(kw)) best = Math.max(best, 15)

  return best
}

function visitsOf(visits: VisitMap, path: string): number {
  return visits[path]?.n ?? 0
}

/**
 * 匹配并排序：分数降序 → 访问频次降序 → 标题长度升序（短的更可能是想找的那个）。
 * 关键词为空时返回全量（保持命令面板「不输入也能逛」的行为）。
 */
export function matchNav(index: NavIndexItem[], rawKw: string, visits: VisitMap = {}, limit = 50): NavIndexItem[] {
  const kw = rawKw.trim().toLowerCase()
  const scored: { item: NavIndexItem; score: number }[] = []
  for (const item of index) {
    const score = scoreNavItem(item, kw)
    if (score > 0) scored.push({ item, score })
  }
  scored.sort((a, b) => {
    if (b.score !== a.score) return b.score - a.score
    const byVisits = visitsOf(visits, b.item.path) - visitsOf(visits, a.item.path)
    if (byVisits !== 0) return byVisits
    return a.item.title.length - b.item.title.length
  })
  return scored.slice(0, limit).map((s) => s.item)
}

/** 最近访问（按时间倒序），只保留仍在索引里的页面 */
export function recentItems(index: NavIndexItem[], visits: VisitMap, limit = 6): NavIndexItem[] {
  const byPath = new Map(index.map((i) => [i.path, i]))
  return sortVisits(visits)
    .map(({ path }) => byPath.get(path))
    .filter((i): i is NavIndexItem => !!i)
    .slice(0, limit)
}

/** 侧栏搜索框与命令面板共用：同一份索引、同一套排序，避免两处各说各话 */
export function useNavSearch() {
  const { t, te } = useI18n()
  const { topMenus, zones, systemZone, menuTitle } = useNavZones()

  const keyword = ref('')
  const visits = ref<VisitMap>(readVisits())
  const pinyinLoaded = ref(pinyinConverter !== null)
  void preloadNavPinyin().then(() => {
    pinyinLoaded.value = true
  })

  /** 别名来自 `nav.json` 的 `nav.alias.<MenuName>`（逗号分隔）；未登记即无别名 */
  function aliasOf(name: string): string[] {
    const key = `nav.alias.${name}`
    if (!te(key)) return []
    return String(t(key))
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
  }

  const index = computed(() => {
    void pinyinLoaded.value
    return buildNavIndex(
      collectNavEntries(topMenus.value, zones.value, systemZone.value, menuTitle),
      menuTitle,
      aliasOf,
    )
  })

  const results = computed(() => matchNav(index.value, keyword.value, visits.value))
  const recents = computed(() => recentItems(index.value, visits.value))

  function refreshVisits() {
    visits.value = readVisits()
  }

  /** 记一次访问并刷新本地缓存（搜索结果 / 命令面板跳转时调用） */
  function visit(path: string) {
    recordVisit(path)
    refreshVisits()
  }

  return { keyword, index, results, recents, aliasOf, refreshVisits, visit }
}
