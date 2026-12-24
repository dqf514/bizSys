import { computed, unref, type Ref } from 'vue'
import { useAuthStore } from '@/stores/auth'
import * as authApi from '@/api/auth'
import { hashKey36 } from './useColumnSettings'

/**
 * 列表筛选方案（保存常用查询条件组合）：内嵌在 SearchBar 中，全站 113 个列表页共用。
 * 持久化复用 `PUT /admin/prefs`（key ≤ 32 / value ≤ 1024），按用户跨设备同步。
 * 只存取 SearchBar 声明的 fields 键，不动外部状态（如状态页签 status）。
 */

export interface FilterPreset {
  name: string
  values: Record<string, unknown>
}

export const MAX_FILTER_PRESETS = 8
export const MAX_PRESET_VALUE_CHARS = 1000

export function filterPresetKey(path: string): string {
  return `flt.${hashKey36(path)}`
}

/** 快照当前筛选：只提取 fields 中的键，省略空值（undefined/null/''/空数组）并拷贝数组 */
export function extractPresetValues(
  model: Record<string, unknown>,
  fields: ReadonlyArray<{ key: string }>,
): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  for (const f of fields) {
    const v = model[f.key]
    if (v === undefined || v === null || v === '') continue
    if (Array.isArray(v) && v.length === 0) continue
    out[f.key] = Array.isArray(v) ? [...v] : v
  }
  return out
}

/** 应用方案到 modelValue：先清掉 fields 键的旧值再铺方案值，非 fields 键（如 status）保持不变 */
export function mergePresetModel(
  current: Record<string, unknown>,
  fields: ReadonlyArray<{ key: string }>,
  values: Record<string, unknown>,
): Record<string, unknown> {
  const next: Record<string, unknown> = { ...current }
  for (const f of fields) next[f.key] = undefined
  for (const [k, v] of Object.entries(values)) next[k] = Array.isArray(v) ? [...v] : v
  return next
}

export function parseFilterPresets(raw: unknown): FilterPreset[] {
  if (typeof raw !== 'string' || !raw) return []
  try {
    const arr: unknown = JSON.parse(raw)
    if (!Array.isArray(arr)) return []
    const out: FilterPreset[] = []
    for (const item of arr) {
      if (!item || typeof item !== 'object') continue
      const rec = item as { name?: unknown; values?: unknown }
      if (typeof rec.name !== 'string' || !rec.name.trim()) continue
      if (!rec.values || typeof rec.values !== 'object' || Array.isArray(rec.values)) continue
      out.push({ name: rec.name.trim().slice(0, 40), values: rec.values as Record<string, unknown> })
    }
    return out.slice(0, MAX_FILTER_PRESETS)
  } catch {
    return []
  }
}

export function serializeFilterPresets(list: FilterPreset[]): string {
  return JSON.stringify(list)
}

export function useFilterPresets(routePath: string | Ref<string>) {
  const auth = useAuthStore()
  const prefKey = computed(() => filterPresetKey(unref(routePath)))

  const presets = computed<FilterPreset[]>(() => parseFilterPresets(auth.user?.prefs?.[prefKey.value]))

  function persist(next: FilterPreset[]): boolean {
    const raw = serializeFilterPresets(next)
    if (raw.length > MAX_PRESET_VALUE_CHARS) return false
    if (auth.user) auth.user.prefs = { ...(auth.user.prefs ?? {}), [prefKey.value]: raw }
    authApi.updatePrefs({ [prefKey.value]: raw }).catch(() => {
      /* 保留本地状态；服务端同步尽力而为 */
    })
    return true
  }

  function save(name: string, values: Record<string, unknown>): 'ok' | 'invalid' | 'limit' {
    const clean = name.trim().slice(0, 40)
    if (!clean) return 'invalid'
    const cur = presets.value
    const idx = cur.findIndex((p) => p.name === clean)
    const next = idx >= 0
      ? cur.map((p, i) => (i === idx ? { name: clean, values } : p))
      : [{ name: clean, values }, ...cur].slice(0, MAX_FILTER_PRESETS)
    return persist(next) ? 'ok' : 'limit'
  }

  function remove(name: string): void {
    persist(presets.value.filter((p) => p.name !== name))
  }

  return { presets, save, remove }
}
