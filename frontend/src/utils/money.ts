/**
 * 金额运算统一入口 —— **前端不要再用裸 `number` 做金额的加减乘**。
 *
 * 背景（P2-3）：前端散落着 `Math.round(x * 100) / 100`、`reduce((s, it) => s + qty * unitPrice)`
 * 这类写法，与后端两套口径都不一致，预览合计与保存后的 `totalAmount` 可差 1 分：
 *
 * | 后端位置 | 口径 | 对应导出 |
 * | --- | --- | --- |
 * | `oa/service.py::_normalize_money_values` → `round(amount * rate, 2)` | Python `round(float)`：**双精度数的精确二进制值**上做 half-even | `roundHalfEven` |
 * | `oa/service.py::_eval_formula` → `round(raw_value, digits)` | 同上 | `roundHalfEven` |
 * | `sales/service.py::_apply_items` → `(Decimal(qty) * Decimal(unit_price)).quantize(Decimal("0.01"))` | **十进制精确**乘积后 half-even 量化 | `mulMoney` |
 * | `sales/service.py::_apply_items` → `sum(Decimal...)` | 十进制精确求和 | `sumMoney` |
 *
 * 两套口径**不等价**：`Decimal("3") * Decimal("0.335") = 1.005` → half-even → `1.00`；
 * 而 JS 的 `3 * 0.335 = 1.0050000000000001`（二进制误差）→ 精确二进制 half-even → `1.01`。
 * 所以按后端用的是哪一套，分别调 `mulMoney` / `roundHalfEven`，不要混用。
 *
 * 全部用 BigInt 在精确值上算，不引入 npm 依赖。
 */

/* ------------------------------------------------------------------ */
/* 十进制精确表示                                                       */
/* ------------------------------------------------------------------ */

interface Decimal {
  /** 有效数字（带符号） */
  m: bigint
  /** 小数位数（>= 0） */
  s: number
}

/**
 * 把 `number` 精确拆成十进制表示。
 *
 * 用 `String(n)` 的**最短往返**十进制串（`0.335` / `1.5e-7` / `-12`），这与后端
 * pydantic 把 JSON 数字解析成 `Decimal` 的口径一致（`Decimal(str(value))`）。
 */
function toDecimal(n: number): Decimal {
  if (!Number.isFinite(n)) return { m: 0n, s: 0 }
  if (n === 0) return { m: 0n, s: 0 }
  const raw = String(n)
  const negative = raw.startsWith('-')
  const body = negative ? raw.slice(1) : raw
  const [mantissa, expPart] = body.split('e')
  const exp = expPart ? Number.parseInt(expPart, 10) : 0
  const [intPart, fracPart = ''] = (mantissa ?? '0').split('.')
  let m = BigInt((intPart || '0') + fracPart)
  if (negative) m = -m
  const s = fracPart.length - exp
  if (s < 0) return { m: m * 10n ** BigInt(-s), s: 0 }
  return { m, s }
}

/** 十进制 → number（先拼字符串再 parseFloat，避免 BigInt→number 溢出丢精度） */
function toNumber(d: Decimal): number {
  const negative = d.m < 0n
  const abs = (negative ? -d.m : d.m).toString().padStart(d.s + 1, '0')
  const int = abs.slice(0, abs.length - d.s) || '0'
  const frac = d.s > 0 ? `.${abs.slice(abs.length - d.s)}` : ''
  return Number(`${negative ? '-' : ''}${int}${frac}`)
}

/** 把两个十进制对齐到相同小数位 */
function align(a: Decimal, b: Decimal): { m1: bigint; m2: bigint; s: number } {
  const s = Math.max(a.s, b.s)
  return {
    m1: a.m * 10n ** BigInt(s - a.s),
    m2: b.m * 10n ** BigInt(s - b.s),
    s,
  }
}

/** 十进制 half-even 量化到 `digits` 位 */
function quantize(d: Decimal, digits: number): number {
  if (d.s <= digits) return toNumber({ m: d.m * 10n ** BigInt(digits - d.s), s: digits })
  const div = 10n ** BigInt(d.s - digits)
  const half = div / 2n
  let q = d.m / div
  const r = d.m % div
  const absR = r < 0n ? -r : r
  const step = d.m < 0n ? -1n : 1n
  // 四舍六入五成双：恰好一半时取偶数
  if (absR > half) q += step
  else if (absR === half && q % 2n !== 0n) q += step
  return toNumber({ m: q, s: digits })
}

/* ------------------------------------------------------------------ */
/* 导出                                                                */
/* ------------------------------------------------------------------ */

/**
 * Python `round(x, digits)` 的精确移植：**在双精度数的精确二进制值上做
 * round-half-to-even（银行家舍入）**。
 *
 * `Math.round(x * 10**d) / 10**d` 与之不同：既是「四舍五入」而非「四舍六入五成双」，
 * 又会先引入一次乘法的二进制误差（`2.675 * 100 = 267.49999999999997`）。
 *
 * 对齐后端 `oa/service.py` 的 `round(...)`（公式 ROUND 与 money 字段的 `rmb_amount`）。
 */
export function roundHalfEven(value: number, digits: number): number {
  if (!Number.isFinite(value) || value === 0) return value
  const buf = new ArrayBuffer(8)
  const f64 = new Float64Array(buf)
  const u64 = new BigUint64Array(buf)
  f64[0] = value
  const bits = u64[0]!
  const negative = (bits >> 63n) === 1n
  const expRaw = Number((bits >> 52n) & 0x7ffn)
  let mant = bits & 0xfffffffffffffn
  let exp2: number
  if (expRaw === 0) {
    exp2 = -1074 // 次正规数
  } else {
    mant |= 1n << 52n
    exp2 = expRaw - 1075
  }
  if (mant === 0n) return 0
  // 目标：q = round_half_even(|value| * 10**digits)，即 mant * 2^exp2 * 10^digits
  const pow10 = digits >= 0 ? 10n ** BigInt(digits) : 1n
  const pow10Inv = digits < 0 ? 10n ** BigInt(-digits) : 1n
  const numerator = mant * (1n << BigInt(Math.max(exp2, 0))) * pow10
  const denominator = (1n << BigInt(Math.max(-exp2, 0))) * pow10Inv
  let q = numerator / denominator
  const r = numerator % denominator
  const twice = r * 2n
  if (twice > denominator) q += 1n
  else if (twice === denominator && q % 2n === 1n) q += 1n
  // 单次 IEEE 运算（除法/乘法都是正确舍入）→ 与 Python float(q / 10**d) 同结果
  const out = digits >= 0 ? Number(q) / Number(pow10) : Number(q) * Number(pow10Inv)
  return negative ? -out : out
}

/**
 * `Decimal(a) * Decimal(b)` 后 `quantize(10^-digits)`（half-even）。
 *
 * 对齐后端 `sales/service.py::_apply_items` 的行金额 —— **十进制精确乘积**，不是
 * 二进制乘积。报价明细的「数量 × 单价」必须走这里，否则预览与保存后的 `totalAmount`
 * 会差 1 分。
 */
export function mulMoney(a: number, b: number, digits = 2): number {
  if (!Number.isFinite(a) || !Number.isFinite(b)) return 0
  const da = toDecimal(a)
  const db = toDecimal(b)
  return quantize({ m: da.m * db.m, s: da.s + db.s }, digits)
}

/**
 * 十进制精确求和（可选量化）。
 *
 * 对齐后端 `sum((it.amount for it in db_items), Decimal("0"))` —— 逐项已是量化后的
 * 两位小数，所以求和本身不引入误差。
 */
export function sumMoney(values: number[], digits = 2): number {
  let acc: Decimal = { m: 0n, s: 0 }
  for (const v of values) {
    if (!Number.isFinite(v)) continue
    const d = toDecimal(v)
    const { m1, m2, s } = align(acc, d)
    acc = { m: m1 + m2, s }
  }
  return quantize(acc, digits)
}

/** 十进制精确相减后量化（合同额 − 已回款这类「展示用差额」） */
export function subMoney(a: number, b: number, digits = 2): number {
  const da = toDecimal(a)
  const db = toDecimal(b)
  const { m1, m2, s } = align(da, db)
  return quantize({ m: m1 - m2, s }, digits)
}

/** 把可能是 `null` / 字符串的金额安全转成 number（不可解析 → 0） */
export function toAmount(v: number | string | null | undefined): number {
  if (v === null || v === undefined || v === '') return 0
  const n = typeof v === 'number' ? v : Number(v)
  return Number.isFinite(n) ? n : 0
}
