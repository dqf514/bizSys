/**
 * 导航访问记录（0.40.0）。
 *
 * 只服务「检索排序」：同分时常用页面排前面 + 命令面板的「最近访问」。
 * 因此**只落 localStorage**（`bs.navVisits`），不进后端 —— 丢了只影响排序，
 * 也避免给「谁常用哪一页」建第二份真相。
 *
 * 单独成文件（不依赖 i18n / 菜单树 / 拼音）：`router/guards.ts` 只记路径，
 * 不必把整套检索依赖拖进路由模块。
 */

export const NAV_VISITS_KEY = 'bs.navVisits'
/** 访问记录上限（按最近时间淘汰） */
export const VISIT_LIMIT = 200

export interface VisitStat {
  n: number
  at: number
}

export type VisitMap = Record<string, VisitStat>

/**
 * 按「最近时间倒序」排访问记录；时间戳相同（同一毫秒内连续记录）时**后写入的排前**，
 * 否则淘汰会留下一批最早写入的键（`slice` 截断是稳定排序，同分保留插入顺序）。
 */
export function sortVisits(visits: VisitMap): { path: string; stat: VisitStat }[] {
  return Object.entries(visits)
    .map(([path, stat], i) => ({ path, stat, i }))
    .sort((a, b) => b.stat.at - a.stat.at || b.i - a.i)
    .map(({ path, stat }) => ({ path, stat }))
}

export function readVisits(): VisitMap {
  try {
    const raw = localStorage.getItem(NAV_VISITS_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw) as unknown
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {}
    const out: VisitMap = {}
    for (const [path, stat] of Object.entries(parsed as Record<string, unknown>)) {
      if (!stat || typeof stat !== 'object') continue
      const n = Number((stat as VisitStat).n)
      const at = Number((stat as VisitStat).at)
      if (!Number.isFinite(n) || !Number.isFinite(at)) continue
      out[path] = { n, at }
    }
    return out
  } catch {
    return {}
  }
}

/** 记录一次访问；超上限按最近时间淘汰。localStorage 不可用时静默降级。 */
export function recordVisit(path: string): void {
  if (!path) return
  try {
    const visits = readVisits()
    const prev = visits[path]
    visits[path] = { n: (prev?.n ?? 0) + 1, at: Date.now() }
    const trimmed = Object.fromEntries(
      sortVisits(visits)
        .slice(0, VISIT_LIMIT)
        .map(({ path: p, stat }) => [p, stat]),
    )
    localStorage.setItem(NAV_VISITS_KEY, JSON.stringify(trimmed))
  } catch {
    /* localStorage 不可用：排序退化为纯分数，功能不受影响 */
  }
}
