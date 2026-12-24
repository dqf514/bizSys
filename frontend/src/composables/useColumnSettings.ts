import { computed, type ComputedRef } from 'vue'
import { useAuthStore } from '@/stores/auth'
import * as authApi from '@/api/auth'
import type { ListColumn } from '@/components/list/types'

/**
 * 全站数据表「视图个性化」（FB202612160013）：列显示/隐藏 + 列宽 + 列顺序自定义，按用户持久化。
 *
 * - **单一集成点 = `ResponsiveTable`**：ListTable 与 LedgerPage（20+ 台账）都走它，
 *   所以所有数据表视图自动获得该能力，页面无需任何改动。
 * - **持久化走既有用户偏好**（`PUT /admin/prefs`，key ≤ 32 / value ≤ 1024，服务端强制）：
 *   key = `cols.<路由路径>`（数字段归一为 `#`，避免详情页按 id 分裂；超长回落 djb2 哈希），
 *   value = 紧凑 JSON `{"h":[隐藏列],"w":{列:宽度},"o":[列顺序]}`，全空时存 `{}`。
 * - 读取源是 `auth.user.prefs`（`/auth/me` 下发）——与收藏夹 / Dock 同一套机制，
 *   写入时乐观更新本地再尽力同步服务端（失败保留本地状态）。
 */

export interface ColumnSettingsState {
  /** 隐藏的列 prop */
  hidden: string[]
  /** 列宽覆盖（prop → px） */
  widths: Record<string, number>
  /** 自定义列顺序（未自定义时省略该键，保持旧偏好解析结果向后兼容） */
  order?: string[]
}

export const EMPTY_COLUMN_SETTINGS: ColumnSettingsState = { hidden: [], widths: {} }

/** djb2 → base36（pref key 超 32 字符时的稳定回落，同一路径永远同键） */
export function hashKey36(s: string): string {
  let h = 5381
  for (let i = 0; i < s.length; i += 1) h = ((h << 5) + h + s.charCodeAt(i)) >>> 0
  return h.toString(36)
}

export function columnPrefKey(path: string): string {
  const segs = path
    .split('/')
    .filter(Boolean)
    .map((s) => (/^\d+$/.test(s) ? '#' : s))
  const key = `cols.${segs.join('.')}`
  return key.length <= 32 ? key : `cols.${hashKey36(path)}`
}

function sanitizeOrder(raw: unknown): string[] {
  if (!Array.isArray(raw)) return []
  return [...new Set(raw.filter((x): x is string => typeof x === 'string' && !!x))]
}

export function parseColumnSettings(raw: unknown): ColumnSettingsState {
  if (typeof raw !== 'string' || !raw) return { hidden: [], widths: {} }
  try {
    const obj = JSON.parse(raw) as { h?: unknown; w?: unknown; o?: unknown }
    const hidden = Array.isArray(obj.h) ? obj.h.filter((x): x is string => typeof x === 'string') : []
    const widths: Record<string, number> = {}
    if (obj.w && typeof obj.w === 'object') {
      for (const [k, v] of Object.entries(obj.w as Record<string, unknown>)) {
        const n = Number(v)
        if (Number.isFinite(n) && n >= 40 && n <= 1200) widths[k] = Math.round(n)
      }
    }
    const order = sanitizeOrder(obj.o)
    return order.length ? { hidden, widths, order } : { hidden, widths }
  } catch {
    return { hidden: [], widths: {} }
  }
}

export function serializeColumnSettings(s: ColumnSettingsState): string {
  const out: { h?: string[]; w?: Record<string, number>; o?: string[] } = {}
  if (s.hidden.length) out.h = s.hidden
  if (Object.keys(s.widths).length) out.w = s.widths
  if (s.order?.length) out.o = s.order
  return JSON.stringify(out)
}

export function isDefaultColumnSettings(s: ColumnSettingsState): boolean {
  return !s.hidden.length && !Object.keys(s.widths).length && !s.order?.length
}

/** 按 order 重排列：在 order 中列出的列按序排前，未列出的新列保持原相对顺序排在后面 */
function sortByOrder(columns: ListColumn[], order: string[]): ListColumn[] {
  if (!order.length) return columns
  const rank = new Map(order.map((p, i) => [p, i] as const))
  return columns
    .map((c, idx) => ({ c, idx }))
    .sort((a, b) => {
      const ra = rank.get(a.c.prop) ?? Number.MAX_SAFE_INTEGER
      const rb = rank.get(b.c.prop) ?? Number.MAX_SAFE_INTEGER
      return ra === rb ? a.idx - b.idx : ra - rb
    })
    .map((x) => x.c)
}

/** 应用个性化：过滤隐藏列 + 套列宽覆盖 + 应用列顺序 */
export function applyColumnSettings(columns: ListColumn[], s: ColumnSettingsState): ListColumn[] {
  if (isDefaultColumnSettings(s)) return columns
  const hidden = new Set(s.hidden)
  const filtered = columns
    .filter((c) => !hidden.has(c.prop))
    .map((c) => {
      const w = s.widths[c.prop]
      return w ? { ...c, width: w, minWidth: undefined } : c
    })
  return s.order?.length ? sortByOrder(filtered, s.order) : filtered
}

/** 在有效列顺序基础上把 prop 移动 delta 步（返回完整顺序数组；越界时原样返回当前有效顺序） */
export function moveColumnOrder(
  naturalProps: string[],
  currentOrder: string[] | undefined,
  prop: string,
  delta: number,
): string[] {
  const ordered = currentOrder?.length
    ? sortByOrder(naturalProps.map((p) => ({ prop: p })), currentOrder).map((c) => c.prop)
    : [...naturalProps]
  const idx = ordered.indexOf(prop)
  const target = idx + delta
  if (idx < 0 || target < 0 || target >= ordered.length) return ordered
  const next = [...ordered]
  const tmp = next[idx] as string
  next[idx] = next[target] as string
  next[target] = tmp
  return next
}

export function useColumnSettings(tableKey: ComputedRef<string>) {
  const auth = useAuthStore()

  const state = computed<ColumnSettingsState>(() =>
    parseColumnSettings(auth.user?.prefs?.[tableKey.value]),
  )

  const isCustomized = computed(() => !isDefaultColumnSettings(state.value))

  function apply(columns: ListColumn[]): ListColumn[] {
    return applyColumnSettings(columns, state.value)
  }

  function persist(next: ColumnSettingsState) {
    const value = serializeColumnSettings(next)
    if (auth.user) auth.user.prefs = { ...(auth.user.prefs ?? {}), [tableKey.value]: value }
    authApi.updatePrefs({ [tableKey.value]: value }).catch(() => {
      /* 保留本地状态；服务端同步尽力而为（与收藏夹同口径） */
    })
  }

  function toggle(prop: string) {
    const cur = state.value
    const hidden = cur.hidden.includes(prop)
      ? cur.hidden.filter((p) => p !== prop)
      : [...cur.hidden, prop]
    persist({ ...cur, hidden })
  }

  function setWidth(prop: string, width: number | null | undefined) {
    const cur = state.value
    const widths = { ...cur.widths }
    if (width === null || width === undefined || !Number.isFinite(width)) delete widths[prop]
    else widths[prop] = Math.round(width)
    persist({ ...cur, widths })
  }

  function move(prop: string, delta: number, naturalProps: string[]) {
    const cur = state.value
    const nextOrder = moveColumnOrder(naturalProps, cur.order, prop, delta)
    if (nextOrder.join(' ') === naturalProps.join(' ')) {
      const { order: _drop, ...rest } = cur
      persist(rest)
    } else {
      persist({ ...cur, order: nextOrder })
    }
  }

  function reset() {
    persist({ hidden: [], widths: {} })
  }

  return { state, isCustomized, apply, toggle, setWidth, move, reset }
}
