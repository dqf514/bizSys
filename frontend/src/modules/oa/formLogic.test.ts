import { describe, expect, it } from 'vitest'
import {
  calcLeaveDays,
  evalConditionGroup,
  evalFormula,
  evalRuleValue,
  formulaRefs,
  hoursOf,
  isEmptyValue,
  isFormulaBroken,
  normalizeScalar,
  sumOfColumn,
} from './formLogic'
import type { OaConditionGroup } from '@/api/types'

describe('formulaRefs', () => {
  it('collects field refs and dedups', () => {
    expect(formulaRefs('a + b * a')).toEqual(['a', 'b'])
  })

  it('strips wecom type prefixes', () => {
    expect(formulaRefs('Money-a + Number-b')).toEqual(['a', 'b'])
  })

  it('aggregate call args are not counted as refs', () => {
    expect(formulaRefs('SUM(t1.c1) + HOURS(d1)')).toEqual([])
    expect(formulaRefs('SUM(t1.c1) + x')).toEqual(['x'])
  })

  it('empty expression returns empty array', () => {
    expect(formulaRefs('')).toEqual([])
    expect(formulaRefs(undefined)).toEqual([])
  })
})

describe('sumOfColumn', () => {
  it('sums a detail table column', () => {
    const data = { t1: [{ c1: 10 }, { c1: 5 }, { c1: '3' }] }
    expect(sumOfColumn(data, 't1', 'c1')).toBe(18)
  })

  it('skips empty and boolean cells', () => {
    const data = { t1: [{ c1: 10 }, { c1: null }, { c1: '' }, { c1: true }] }
    expect(sumOfColumn(data, 't1', 'c1')).toBe(10)
  })

  it('missing table returns null', () => {
    expect(sumOfColumn({ t1: [] }, 't2', 'c1')).toBeNull()
  })

  it('empty table returns 0', () => {
    expect(sumOfColumn({ t1: [] }, 't1', 'c1')).toBe(0)
  })
})

describe('hoursOf', () => {
  it('plain number', () => {
    expect(hoursOf(8)).toBe(8)
  })

  it('object with hours field', () => {
    expect(hoursOf({ hours: 4.5 })).toBe(4.5)
  })

  it('start/end difference in hours', () => {
    expect(hoursOf({ start: '2026-11-24 09:00', end: '2026-11-24 17:30' })).toBe(8.5)
  })

  it('start/end array', () => {
    expect(hoursOf(['2026-11-24 09:00', '2026-11-24 12:00'])).toBe(3)
  })

  it('end before start returns null', () => {
    expect(hoursOf({ start: '2026-11-24 17:00', end: '2026-11-24 09:00' })).toBeNull()
  })

  it('empty value returns null', () => {
    expect(hoursOf(null)).toBeNull()
    expect(hoursOf(undefined)).toBeNull()
    expect(hoursOf('')).toBeNull()
  })
})

describe('evalFormula', () => {
  it('arithmetic with field refs', () => {
    expect(evalFormula('a + b * 2', { a: 1, b: 3 })).toBe(7)
    expect(evalFormula('(a + b) * 2', { a: 1, b: 3 })).toBe(8)
  })

  it('wecom prefixed notation', () => {
    expect(evalFormula('Money-qty * Money-price', { qty: 3, price: 9.5 })).toBe(28.5)
  })

  it('unknown field makes the whole expression unevaluable', () => {
    expect(evalFormula('a + missing', { a: 1 })).toBeNull()
  })

  it('non numeric field value counts as 0', () => {
    expect(evalFormula('a + b', { a: 'x', b: 2 })).toBe(2)
  })

  it('SUM aggregates a detail table column', () => {
    const data = { t1: [{ c1: 10 }, { c1: 5 }], x: 1 }
    expect(evalFormula('SUM(t1.c1)', data)).toBe(15)
    expect(evalFormula('SUM(t1.c1) + x', data)).toBe(16)
  })

  it('HOURS reads duration', () => {
    const data = { d1: { start: '2026-11-24 09:00', end: '2026-11-24 17:00' } }
    expect(evalFormula('HOURS(d1)', data)).toBe(8)
    expect(evalFormula('HOURS(d1) * 2', data)).toBe(16)
  })

  it('aggregates mixed with plain fields', () => {
    const data = { t1: [{ c1: 10 }], rate: 0.5, d1: 4 }
    expect(evalFormula('SUM(t1.c1) * rate + HOURS(d1)', data)).toBe(9)
  })

  it('uses RMB amounts from multi-currency money fields', () => {
    const data = {
      price: { currency: 'USD', amount: 10, exchange_rate: 7.2, rmb_amount: 72 },
      t1: [{ cost: { amount: 20, exchange_rate: 0.8, rmb_amount: 16 } }],
    }
    expect(evalFormula('price + SUM(t1.cost)', data)).toBe(88)
  })

  it('supports ROUND expressions', () => {
    expect(evalFormula('ROUND(price / 3, 2)', { price: 10 })).toBe(3.33)
  })

  /**
   * ROUND 必须与 Python `round()` 同为 **银行家舍入**（round-half-to-even，
   * 且在双精度数的精确二进制值上判定）。`Math.round(x * 10**d) / 10**d` 两点都不满足。
   */
  it('ROUND uses banker rounding on the exact binary value', () => {
    expect(evalFormula('ROUND(v, 0)', { v: 2.5 })).toBe(2)
    expect(evalFormula('ROUND(v, 0)', { v: 3.5 })).toBe(4)
    expect(evalFormula('ROUND(v, 0)', { v: -2.5 })).toBe(-2)
    // 2.675 的精确二进制值是 2.674999999999999822…，Python round → 2.67
    expect(evalFormula('ROUND(v, 2)', { v: 2.675 })).toBe(2.67)
    // 1.005 的精确二进制值略小于 1.005，Python round → 1
    expect(evalFormula('ROUND(v, 2)', { v: 1.005 })).toBe(1)
    expect(evalFormula('ROUND(v, 2)', { v: 1.015 })).toBe(1.01)
    // 省略位数 = round(x, 0)
    expect(evalFormula('ROUND(v)', { v: 2.5 })).toBe(2)
  })

  it('aggregate calls outside the backend regex make the whole expression unevaluable', () => {
    // 后端 _ROUND_CALL_RE 的内层表达式不得含括号 → 抽不掉 → AST 里留下非 _v 的 Call → None
    expect(evalFormula('ROUND((a + b) / 2, 1)', { a: 1, b: 3 })).toBeNull()
    // SUM 必须带 表key.列key
    expect(evalFormula('SUM(t1)', { t1: [{ c1: 1 }] })).toBeNull()
    // ROUND 的位数必须是纯数字
    expect(evalFormula('ROUND(a, 1 + 1)', { a: 1.234 })).toBeNull()
  })

  it('division by zero returns null', () => {
    expect(evalFormula('a / b', { a: 1, b: 0 })).toBeNull()
  })

  it('empty expression returns null', () => {
    expect(evalFormula('', {})).toBeNull()
    expect(evalFormula(undefined, {})).toBeNull()
  })
})

describe('isFormulaBroken', () => {
  it('no expression is not an error (backend skips it too)', () => {
    expect(isFormulaBroken('', {})).toBe(false)
    expect(isFormulaBroken('   ', {})).toBe(false)
    expect(isFormulaBroken(undefined, {})).toBe(false)
  })

  it('evaluable expression is not broken', () => {
    expect(isFormulaBroken('a + b', { a: 1, b: 2 })).toBe(false)
  })

  it('configured but unevaluable expression is broken (backend raises 62003)', () => {
    expect(isFormulaBroken('a + missing', { a: 1 })).toBe(true)
    expect(isFormulaBroken('a / b', { a: 1, b: 0 })).toBe(true)
  })
})

/* ---------- 条件真值表：必须与 backend/app/modules/approval/condition.py 逐条一致 ---------- */

describe('isEmptyValue', () => {
  it('matches backend is_empty_value', () => {
    expect(isEmptyValue(null)).toBe(true)
    expect(isEmptyValue(undefined)).toBe(true)
    expect(isEmptyValue('')).toBe(true)
    expect(isEmptyValue('   ')).toBe(true) // 后端 strip() 后为空
    expect(isEmptyValue([])).toBe(true)
    expect(isEmptyValue({})).toBe(true)
    // 0 / false **不是** 空值 —— 旧前端实现也没错，但必须锁住
    expect(isEmptyValue(0)).toBe(false)
    expect(isEmptyValue(false)).toBe(false)
    expect(isEmptyValue('0')).toBe(false)
  })
})

describe('normalizeScalar', () => {
  it('normalizes money objects to numbers', () => {
    expect(normalizeScalar({ currency: 'USD', amount: 10, rmb_amount: 72 })).toBe(72)
    expect(normalizeScalar({ amount: 20 })).toBe(20)
    expect(normalizeScalar({ currency: 'CNY' })).toBeNull()
  })

  it('normalizes attendance atoms', () => {
    expect(normalizeScalar({ hours: 4.5 })).toBe(4.5)
    // float() 失败时后端原样返回 dict（不是 None）
    expect(normalizeScalar({ hours: 'x' })).toEqual({ hours: 'x' })
  })

  it('normalizes strings', () => {
    expect(normalizeScalar('  5  ')).toBe(5)
    expect(normalizeScalar('5.0')).toBe(5)
    expect(normalizeScalar('true')).toBe(true)
    expect(normalizeScalar('FALSE')).toBe(false)
    expect(normalizeScalar('abc')).toBe('abc')
    // Python int() 不接受指数写法 → 回落原串
    expect(normalizeScalar('1e5')).toBe('1e5')
  })

  it('keeps null and empty string as-is', () => {
    expect(normalizeScalar(null)).toBeNull()
    expect(normalizeScalar('')).toBe('')
  })
})

describe('evalRuleValue truth table (backend = source of truth)', () => {
  it('ne on an empty actual value is TRUE (old frontend returned false)', () => {
    expect(evalRuleValue('ne', null, 'x')).toBe(true)
    expect(evalRuleValue('ne', '', 'x')).toBe(true)
    expect(evalRuleValue('ne', undefined, 'x')).toBe(true)
    expect(evalRuleValue('ne', 'x', 'x')).toBe(false)
  })

  it('eq on an empty actual value compares, it does not short-circuit to false', () => {
    expect(evalRuleValue('eq', '', '')).toBe(true)
    expect(evalRuleValue('eq', null, null)).toBe(true)
    expect(evalRuleValue('eq', null, 'x')).toBe(false)
  })

  it('numeric ops on null/empty are FALSE (old frontend coerced them to 0)', () => {
    expect(evalRuleValue('gt', null, -1)).toBe(false)
    expect(evalRuleValue('gte', null, 0)).toBe(false)
    expect(evalRuleValue('lt', null, 1)).toBe(false)
    expect(evalRuleValue('lte', '', 0)).toBe(false)
  })

  it('numeric ops on arrays are FALSE (old frontend used Number(array))', () => {
    expect(evalRuleValue('gt', [5], 1)).toBe(false)
    expect(evalRuleValue('lte', [5], 9)).toBe(false)
  })

  it('numeric ops read money objects and attendance atoms', () => {
    expect(evalRuleValue('gte', { rmb_amount: 100 }, 100)).toBe(true)
    expect(evalRuleValue('gt', { amount: 10 }, 5)).toBe(true)
    expect(evalRuleValue('gt', { hours: 8 }, 4)).toBe(true)
    expect(evalRuleValue('gt', { rmb_amount: 'x' }, 4)).toBe(false)
  })

  it('between is a closed interval and needs at least one bound', () => {
    expect(evalRuleValue('between', 5, [1, 10])).toBe(true)
    expect(evalRuleValue('between', 1, [1, 10])).toBe(true)
    expect(evalRuleValue('between', 11, [1, 10])).toBe(false)
    expect(evalRuleValue('between', 5, { min: 1, max: 10 })).toBe(true)
    expect(evalRuleValue('between', 5, { lo: 1, hi: 10 })).toBe(true)
    // 两端都缺 → 后端返回 False（旧前端返回 True）
    expect(evalRuleValue('between', 5, [null, null])).toBe(false)
    expect(evalRuleValue('between', 5, {})).toBe(false)
    // 空值不参与区间判定（旧前端 toNum(null)=0 可能落进区间）
    expect(evalRuleValue('between', null, [-10, 10])).toBe(false)
    expect(evalRuleValue('between', '', [-10, 10])).toBe(false)
  })

  it('eq/ne compare normalized scalars, not stringified values', () => {
    // 旧前端 String(5.0) !== String(5)
    expect(evalRuleValue('eq', '5.0', 5)).toBe(true)
    expect(evalRuleValue('eq', ' 5 ', 5)).toBe(true)
    // 旧前端 String({...}) === '[object Object]'
    expect(evalRuleValue('eq', { rmb_amount: 5 }, 5)).toBe(true)
    expect(evalRuleValue('ne', { rmb_amount: 5 }, 5)).toBe(false)
    // 任一侧是 bool 时按布尔真值比较：bool(False) is bool("") → True
    expect(evalRuleValue('eq', true, 'true')).toBe(true)
    expect(evalRuleValue('eq', false, 0)).toBe(true)
    expect(evalRuleValue('eq', false, '')).toBe(true)
    // normalize_scalar 会先把 'false' 转成 False，所以两侧都是 bool → 相等
    expect(evalRuleValue('eq', false, 'false')).toBe(true)
    expect(evalRuleValue('eq', true, 'x')).toBe(true)
  })

  it('empty / not_empty', () => {
    expect(evalRuleValue('empty', '   ', null)).toBe(true)
    expect(evalRuleValue('not_empty', '   ', null)).toBe(false)
    expect(evalRuleValue('empty', 0, null)).toBe(false)
    expect(evalRuleValue('not_empty', 0, null)).toBe(true)
  })

  it('in / contains', () => {
    expect(evalRuleValue('in', 'a', ['a', 'b'])).toBe(true)
    expect(evalRuleValue('in', 'c', ['a', 'b'])).toBe(false)
    expect(evalRuleValue('in', 'a', 'a')).toBe(true)
    expect(evalRuleValue('contains', 'abc', 'b')).toBe(true)
    // 非字符串 → 后端 False（旧前端走 String() 会误判）
    expect(evalRuleValue('contains', 12345, '23')).toBe(false)
    expect(evalRuleValue('contains', null, '')).toBe(false)
  })

  it('array actual values use "contains any" for OA form conditions', () => {
    expect(evalRuleValue('eq', ['a', 'b'], 'a')).toBe(true)
    expect(evalRuleValue('ne', ['a', 'b'], 'c')).toBe(true)
    expect(evalRuleValue('ne', ['a', 'b'], 'a')).toBe(false)
    expect(evalRuleValue('in', ['a', 'b'], ['b', 'z'])).toBe(true)
    expect(evalRuleValue('contains', ['a', 'b'], 'b')).toBe(true)
    // 审批引擎流程分支用 list_eq_contains=False（严格相等）
    expect(evalRuleValue('eq', ['a', 'b'], 'a', false)).toBe(false)
    expect(evalRuleValue('eq', ['a', 'b'], ['a', 'b'], false)).toBe(true)
  })

  it('missing op defaults to eq', () => {
    expect(evalRuleValue(undefined, 'x', 'x')).toBe(true)
    expect(evalRuleValue('', 'x', 'y')).toBe(false)
  })

  it('unknown op is false', () => {
    expect(evalRuleValue('regex', 'x', 'x')).toBe(false)
  })
})

describe('evalConditionGroup', () => {
  const group = (logic: 'and' | 'or', rules: OaConditionGroup['rules']): OaConditionGroup => ({ logic, rules })

  it('no group / no rules is always true', () => {
    expect(evalConditionGroup(null, {})).toBe(true)
    expect(evalConditionGroup(undefined, {})).toBe(true)
    expect(evalConditionGroup(group('and', []), {})).toBe(true)
  })

  it('missing field is treated as null, not undefined', () => {
    // 这条正是「前端隐藏字段 / 服务端判必填」漂移的根因
    expect(evalConditionGroup(group('and', [{ field: 'nope', op: 'ne', value: 'x' }]), {})).toBe(true)
  })

  it('and / or', () => {
    const rules: OaConditionGroup['rules'] = [
      { field: 'a', op: 'eq', value: 1 },
      { field: 'b', op: 'eq', value: 2 },
    ]
    expect(evalConditionGroup(group('and', rules), { a: 1, b: 2 })).toBe(true)
    expect(evalConditionGroup(group('and', rules), { a: 1, b: 3 })).toBe(false)
    expect(evalConditionGroup(group('or', rules), { a: 9, b: 2 })).toBe(true)
  })

  it('nested groups', () => {
    const g = group('and', [
      { field: 'a', op: 'gt', value: 0 },
      {
        op: 'eq',
        logic: 'or',
        rules: [
          { field: 'b', op: 'eq', value: 'x' },
          { field: 'c', op: 'empty' },
        ],
      },
    ])
    expect(evalConditionGroup(g, { a: 1, b: 'x', c: 'y' })).toBe(true)
    expect(evalConditionGroup(g, { a: 1, b: 'z', c: '' })).toBe(true)
    expect(evalConditionGroup(g, { a: 1, b: 'z', c: 'y' })).toBe(false)
    expect(evalConditionGroup(g, { a: 0, b: 'x', c: '' })).toBe(false)
  })
})


describe('hoursOf date and finiteness guards', () => {
  it('rejects calendar rollover dates and hours like strptime', () => {
    expect(hoursOf({ start: '2026-02-31 09:00', end: '2026-03-01 09:00' })).toBeNull()
    expect(hoursOf(['2026-05-01 25:00', '2026-05-01 26:00'])).toBeNull()
    expect(hoursOf({ start: '2026-05-01 09:00', end: '2026-05-01 17:30' })).toBe(8.5)
  })

  it('rejects non-finite numbers', () => {
    expect(hoursOf(Number.POSITIVE_INFINITY)).toBeNull()
    expect(hoursOf(Number.NaN)).toBeNull()
    expect(hoursOf({ hours: 'inf' })).toBeNull()
  })
})

describe('calcLeaveDays', () => {
  it('calculates natural days inclusively', () => {
    expect(calcLeaveDays('2026-12-30', '2026-12-31', false, false)).toBe(2)
    expect(calcLeaveDays('2026-12-30', '2026-12-30', false, false)).toBe(1)
  })

  it('applies half-day adjustments for start pm and end am', () => {
    expect(calcLeaveDays('2026-12-30', '2026-12-31', true, false, 'pm', 'pm')).toBe(1.5)
    expect(calcLeaveDays('2026-12-30', '2026-12-31', true, false, 'am', 'am')).toBe(1.5)
    expect(calcLeaveDays('2026-12-30', '2026-12-30', true, false, 'pm', 'am')).toBe(0)
  })

  it('supports workday counting and rejects invalid ranges', () => {
    expect(calcLeaveDays('2026-12-26', '2026-12-28', false, true)).toBe(1)
    expect(calcLeaveDays('2026-12-31', '2026-12-30', false, false)).toBeNull()
    expect(calcLeaveDays('', '2026-12-30', false, false)).toBeNull()
  })
})
