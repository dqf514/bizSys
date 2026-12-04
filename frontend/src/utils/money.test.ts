/**
 * 金额运算口径测试。
 *
 * 这里的用例是「前端预览 vs 后端落库差 1 分」的真实边界：
 * - `mulMoney` 必须复刻 `Decimal(qty) * Decimal(price)` 的**十进制精确**乘积 + half-even；
 * - `roundHalfEven` 必须复刻 Python `round(float, n)` 的**精确二进制** half-even。
 * 两者在 `3 × 0.335` 上结论不同（1.00 vs 1.01），所以不能互相替代。
 */
import { describe, expect, it } from 'vitest'
import { mulMoney, roundHalfEven, subMoney, sumMoney, toAmount } from './money'

describe('roundHalfEven (mirrors Python round(float, n))', () => {
  it('rounds half to even, not half up', () => {
    expect(roundHalfEven(0.5, 0)).toBe(0)
    expect(roundHalfEven(1.5, 0)).toBe(2)
    expect(roundHalfEven(2.5, 0)).toBe(2)
    expect(roundHalfEven(3.5, 0)).toBe(4)
  })

  it('avoids the multiply-then-round binary error of Math.round', () => {
    // 2.675 的精确二进制值略小于 2.675 → 2 位 half-even 应为 2.67
    // `Math.round(2.675 * 100) / 100` = 2.68（错）
    expect(roundHalfEven(2.675, 2)).toBe(2.67)
    expect(Math.round(2.675 * 100) / 100).toBe(2.68)
  })

  it('handles negatives symmetrically', () => {
    expect(roundHalfEven(-0.5, 0)).toBe(-0)
    expect(roundHalfEven(-2.675, 2)).toBe(-2.67)
  })

  it('passes through zero and non-finite values', () => {
    expect(roundHalfEven(0, 2)).toBe(0)
    expect(roundHalfEven(Number.NaN, 2)).toBeNaN()
    expect(roundHalfEven(Number.POSITIVE_INFINITY, 2)).toBe(Number.POSITIVE_INFINITY)
  })
})

describe('mulMoney (mirrors Decimal(a) * Decimal(b) then quantize)', () => {
  it('quantizes the exact decimal product, not the binary one', () => {
    // Decimal("3") * Decimal("0.335") = 1.005 → half-even → 1.00
    // JS 的 3 * 0.335 = 1.0050000000000001 → 二进制 half-even → 1.01
    expect(mulMoney(3, 0.335)).toBe(1)
    expect(roundHalfEven(3 * 0.335, 2)).toBe(1.01)
  })

  it('matches plain multiplication when the product is exact', () => {
    expect(mulMoney(2, 3)).toBe(6)
    expect(mulMoney(1.5, 2)).toBe(3)
    expect(mulMoney(0.125, 1)).toBe(0.12)
  })

  it('supports more digits', () => {
    expect(mulMoney(1, 0.123456, 4)).toBe(0.1235)
  })

  it('returns 0 for non-finite operands', () => {
    expect(mulMoney(Number.NaN, 2)).toBe(0)
    expect(mulMoney(2, Number.POSITIVE_INFINITY)).toBe(0)
  })
})

describe('sumMoney / subMoney', () => {
  it('sums without float drift', () => {
    // 0.1 + 0.2 在 float 下是 0.30000000000000004
    expect(sumMoney([0.1, 0.2])).toBe(0.3)
  })

  it('keeps 2-digit precision on sums of quantized lines', () => {
    expect(sumMoney([1.01, 2.02, 3.03])).toBe(6.06)
  })

  it('subtracts without float drift', () => {
    expect(subMoney(0.3, 0.1)).toBe(0.2)
    expect(subMoney(1000.1, 999.9)).toBe(0.2)
  })

  it('ignores non-finite entries in a sum', () => {
    expect(sumMoney([1, Number.NaN, 2])).toBe(3)
  })
})

describe('toAmount', () => {
  it('coerces null / empty / numeric strings to 0 or a number', () => {
    expect(toAmount(null)).toBe(0)
    expect(toAmount(undefined)).toBe(0)
    expect(toAmount('')).toBe(0)
    expect(toAmount('12.5')).toBe(12.5)
    expect(toAmount(7)).toBe(7)
    expect(toAmount('abc')).toBe(0)
  })
})
