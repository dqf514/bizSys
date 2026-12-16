import { describe, expect, it } from 'vitest'
import {
  applyColumnSettings,
  columnPrefKey,
  hashKey36,
  isDefaultColumnSettings,
  parseColumnSettings,
  serializeColumnSettings,
} from './useColumnSettings'
import type { ListColumn } from '@/components/list/types'

// scan-literal-ignore (test data only)
describe('columnPrefKey', () => {
  it('maps route path to a stable pref key within the 32-char limit', () => {
    expect(columnPrefKey('/asset/resources')).toBe('cols.asset.resources')
  })

  it('normalizes numeric segments so detail pages share one key', () => {
    expect(columnPrefKey('/project/tasks/12')).toBe('cols.project.tasks.#')
    expect(columnPrefKey('/project/tasks/999')).toBe('cols.project.tasks.#')
  })

  it('falls back to a hash for over-long paths and stays deterministic', () => {
    const long = '/modelcenter/some-extremely-long-segment-name/another-long-one'
    const key = columnPrefKey(long)
    expect(key.length).toBeLessThanOrEqual(32)
    expect(key.startsWith('cols.')).toBe(true)
    expect(key).toBe(columnPrefKey(long))
    expect(hashKey36(long)).toBe(hashKey36(long))
  })
})

describe('parse/serialize column settings', () => {
  it('round-trips hidden columns and widths', () => {
    const s = { hidden: ['a', 'b'], widths: { c: 180 } }
    expect(parseColumnSettings(serializeColumnSettings(s))).toEqual(s)
  })

  it('defaults on garbage input', () => {
    expect(parseColumnSettings(undefined)).toEqual({ hidden: [], widths: {} })
    expect(parseColumnSettings('not json')).toEqual({ hidden: [], widths: {} })
    expect(parseColumnSettings('{"h":"x","w":{"c":-5}}')).toEqual({ hidden: [], widths: {} })
  })

  it('drops out-of-range widths but keeps valid ones', () => {
    const s = parseColumnSettings('{"w":{"a":30,"b":9999,"c":200}}')
    expect(s.widths).toEqual({ c: 200 })
  })

  it('serializes default state to an empty object', () => {
    expect(serializeColumnSettings({ hidden: [], widths: {} })).toBe('{}')
    expect(isDefaultColumnSettings(parseColumnSettings('{}'))).toBe(true)
  })
})

describe('applyColumnSettings', () => {
  const cols: ListColumn[] = [
    { prop: 'a', width: 100 },
    { prop: 'b', minWidth: 150 },
    { prop: 'c', width: 120 },
  ]

  it('returns columns untouched for default settings', () => {
    const s = { hidden: [], widths: {} }
    expect(applyColumnSettings(cols, s)).toBe(cols)
  })

  it('filters hidden columns', () => {
    const out = applyColumnSettings(cols, { hidden: ['b'], widths: {} })
    expect(out.map((c) => c.prop)).toEqual(['a', 'c'])
  })

  it('applies width overrides over minWidth', () => {
    const out = applyColumnSettings(cols, { hidden: [], widths: { b: 300 } })
    const b = out.find((c) => c.prop === 'b')
    expect(b).toMatchObject({ prop: 'b', width: 300 })
    expect(b?.minWidth).toBeUndefined()
  })

  it('ignores overrides for columns that no longer exist', () => {
    const out = applyColumnSettings(cols, { hidden: [], widths: { zz: 300 } })
    expect(out).toHaveLength(3)
  })
})
