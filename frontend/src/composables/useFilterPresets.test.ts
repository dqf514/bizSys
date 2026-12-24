import { describe, expect, it } from 'vitest'
import {
  MAX_FILTER_PRESETS,
  extractPresetValues,
  filterPresetKey,
  mergePresetModel,
  parseFilterPresets,
  serializeFilterPresets,
  type FilterPreset,
} from './useFilterPresets'
import { moveColumnOrder } from './useColumnSettings'

describe('filterPreset helpers', () => {
  it('builds a stable short pref key for any route path', () => {
    const k1 = filterPresetKey('/crm/customers')
    expect(k1.startsWith('flt.')).toBe(true)
    expect(k1.length).toBeLessThanOrEqual(32)
    expect(filterPresetKey('/crm/customers')).toBe(k1)
    expect(filterPresetKey('/contract/contracts')).not.toBe(k1)
  })

  it('extracts only declared field keys and drops empty values', () => {
    const model = { q: 'abc', status: 'approved', tag: [], date: null, partnerType: 'supplier' }
    const fields = [{ key: 'q' }, { key: 'status' }, { key: 'tag' }, { key: 'date' }, { key: 'partnerType' }]
    expect(extractPresetValues(model, fields)).toEqual({ q: 'abc', status: 'approved', partnerType: 'supplier' })
    expect(extractPresetValues({ other: 'x' }, fields)).toEqual({})
  })

  it('merges preset by resetting field keys while preserving non-field model keys', () => {
    const cur = { q: 'old', status: 'draft', date: '2026-01-01', extra: 7 }
    const merged = mergePresetModel(cur, [{ key: 'q' }, { key: 'date' }], { q: 'new' })
    expect(merged).toEqual({ q: 'new', status: 'draft', date: undefined, extra: 7 })
  })

  it('round-trips presets and rejects malformed payloads', () => {
    const list: FilterPreset[] = [{ name: '  My view  ', values: { q: 'x' } }]
    expect(parseFilterPresets(serializeFilterPresets(list))).toEqual([{ name: 'My view', values: { q: 'x' } }])
    expect(parseFilterPresets('bad json')).toEqual([])
    expect(parseFilterPresets('[{"name":"","values":{}},{"name":"a","values":[]}]')).toEqual([])
    const tooMany = Array.from({ length: MAX_FILTER_PRESETS + 4 }, (_, i) => ({ name: `p${i}`, values: {} }))
    expect(parseFilterPresets(serializeFilterPresets(tooMany))).toHaveLength(MAX_FILTER_PRESETS)
  })
})

describe('moveColumnOrder', () => {
  it('swaps a column down and up within natural props', () => {
    const natural = ['a', 'b', 'c', 'd']
    const down = moveColumnOrder(natural, undefined, 'b', 1)
    expect(down).toEqual(['a', 'c', 'b', 'd'])
    const up = moveColumnOrder(natural, down, 'b', -1)
    expect(up).toEqual(natural)
  })

  it('clamps boundaries and respects existing custom order', () => {
    const natural = ['a', 'b', 'c']
    expect(moveColumnOrder(natural, undefined, 'a', -1)).toEqual(['a', 'b', 'c'])
    expect(moveColumnOrder(natural, undefined, 'c', 1)).toEqual(['a', 'b', 'c'])
    expect(moveColumnOrder(natural, ['c', 'b', 'a'], 'c', 1)).toEqual(['b', 'c', 'a'])
  })
})
