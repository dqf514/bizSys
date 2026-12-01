import { describe, expect, it } from 'vitest'
import { formatMoney } from './format'

describe('formatMoney', () => {
  it('formats amount with currency and two decimals', () => {
    expect(formatMoney(123456.5)).toBe('CNY 123,456.50')
    expect(formatMoney('1000', 'CNY', 'en-US')).toBe('CNY 1,000.00')
  })

  it('handles empty and invalid values', () => {
    expect(formatMoney(null)).toBe('-')
    expect(formatMoney(undefined)).toBe('-')
    expect(formatMoney('')).toBe('-')
    expect(formatMoney('not-a-number')).toBe('-')
  })
})
