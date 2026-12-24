import { describe, expect, it } from 'vitest'
import { stableStringify } from './useDirtyGuard'

describe('stableStringify', () => {
  it('is insensitive to object key insertion order but sensitive to value changes', () => {
    const a = { name: 'x', nested: { b: 2, a: 1 }, list: [{ y: 1, x: 2 }] }
    const b = { nested: { a: 1, b: 2 }, list: [{ x: 2, y: 1 }], name: 'x' }
    expect(stableStringify(a)).toBe(stableStringify(b))
    const c = { name: 'y', nested: { b: 2, a: 1 }, list: [{ y: 1, x: 2 }] }
    expect(stableStringify(a)).not.toBe(stableStringify(c))
  })

  it('handles undefined values and top-level undefined safely', () => {
    expect(stableStringify({ a: undefined, b: 1 })).toBe(stableStringify({ b: 1 }))
    expect(stableStringify(undefined)).toBe('')
  })
})
