import { computed, type ComputedRef } from 'vue'
import { useAuthStore } from '@/stores/auth'
import * as authApi from '@/api/auth'
import type { ListColumn } from '@/components/list/types'

/**
 * 全站数据表「视图个性化」（FB202612160013）：列显示/隐藏 + 列宽自定义，按用户持久化。
 *
 * - **单一集成点 = `ResponsiveTable`**：ListTable 与 LedgerPage（20+ 台账）都走它，
 *   所以所有数据表视图自动获得该能力，页面无需任何改动。
 * - **持久化走既有用户偏好**（`PUT /admin/prefs`，key ≤ 32 / value ≤ 1024，服务端强制）：
 *   key = `cols.<路由路径>`（数字段归一为 `#`，避免详情页按 id 分裂；超长回落 djb2 哈希），
 *   value = 紧凑 JSON `{"h":[隐藏列],"w":{列:宽度}}`，全空时存 `{}`。
 * - 读取源是 `auth.user.prefs`（`/auth/me` 下发）——与收藏夹 / Dock 同一套机制，
 *   写入时乐观更新本地再尽力同步服务端（失败保留本地状态）。
 */

export interface ColumnSettingsState {
  /** 隐藏的列 prop */
  hidden: string[]
  /** 列宽覆盖（prop → px） */
  widths: Record<string, number>
}

export const EMPTY_COLUMN_SETTINGS: ColumnSettingsState = { hidden: [], widths: {} }

/** djb2 → base36（pref key 超 32 字符时的稳定回落，同一路径永远同键） */
export function hashKey36(s: string): string {
  let h = 5381
  for (let i = 0; i < s.length; i += 1) h = ((h << 5) + h + s.charCodeAt(i)) >>> 0
  return h.toString(36)
}

/**
 * 路由路径 → 偏好键。数字段（详情页 id）归一为 `#`：同一类表的个性化设置跨实例共享；
 * 结果超 32（`sys_user_pref.pref_key` 上限）时整体哈希，保证服务端不拒。
 */
export function columnPrefKey(path: string): string {
  const segs = path
    .split('/')
    .filter(Boolean)
    .map((s) => (/^\d+$/.test(s) ? '#' : s))
  const key = `cols.${segs.join('.')}`
  return key.length <= 32 ? key : `cols.${hashKey36(path)}`
}

export function parseColumnSettings(raw: unknown): ColumnSettingsState {
  if (typeof raw !== 'string' || !raw) return { hidden: [], widths: {} }
  try {
    const obj = JSON.parse(raw) as { h?: unknown; w?: unknown }
    const hidden = Array.isArray(obj.h) ? obj.h.filter((x): x is string => typeof x === 'string') : []
    const widths: Record<string, number> = {}
    if (obj.w && typeof obj.w === 'object') {
      for (const [k, v] of Object.entries(obj.w as Record<string, unknown>)) {
        const n = Number(v)
        if (Number.isFinite(n) && n >= 40 && n <= 1200) widths[k] = Math.round(n)
      }
    }
    return { hidden, widths }
  } catch {
    return { hidden: [], widths: {} }
  }
}

export function serializeColumnSettings(s: ColumnSettingsState): string {
  const out: { h?: string[]; w?: Record<string, number> } = {}
  if (s.hidden.length) out.h = s.hidden
  if (Object.keys(s.widths).length) out.w = s.widths
  return JSON.stringify(out)
}

export function isDefaultColumnSettings(s: ColumnSettingsState): boolean {
  return !s.hidden.length && !Object.keys(s.widths).length
}

/** 应用个性化：过滤隐藏列 + 套列宽覆盖（width 优先于 minWidth，清空覆盖即回落默认） */
export function applyColumnSettings(columns: ListColumn[], s: ColumnSettingsState): ListColumn[] {
  if (isDefaultColumnSettings(s)) return columns
  const hidden = new Set(s.hidden)
  return columns
    .filter((c) => !hidden.has(c.prop))
    .map((c) => {
      const w = s.widths[c.prop]
      return w ? { ...c, width: w, minWidth: undefined } : c
    })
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

  function reset() {
    persist({ hidden: [], widths: {} })
  }

  return { state, isCustomized, apply, toggle, setWidth, reset }
}
