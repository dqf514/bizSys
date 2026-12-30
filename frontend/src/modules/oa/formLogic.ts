/**
 * OA 表单运行时求值：条件逻辑（显隐/必填/只读）、级联选项过滤。
 *
 * **语义必须与后端逐字对齐**（CLAUDE.md 明写「两端语义必须一致」）：
 * - 条件规则 → `app/modules/approval/condition.py::eval_rule_value`（`list_eq_contains=True`）
 * - 公式 → `app/modules/oa/service.py::_eval_formula / _sum_of_column / _hours_of`
 *
 * 真值表固化在 `formLogic.test.ts`；改了任一侧就要同步另一侧，否则会出现
 * 「前端把字段隐藏了、服务端却判为必填」→ 用户提交后收到 62002 且看不到出错字段。
 */
import type { OaConditionGroup, OaConditionRule, OaField } from '@/api/types'
import { roundHalfEven } from '@/utils/money'

export type OaFormData = Record<string, unknown>

/* ---------- 标量归一与比较（对齐 condition.py） ---------- */

/** Python `float(x)` 的 JS 近似：只接受 number / 数字字符串，其余（含 null/bool/对象/数组）→ null */
function pyFloat(v: unknown): number | null {
  if (typeof v === 'number') return Number.isFinite(v) ? v : null
  if (typeof v === 'string') {
    const s = v.trim()
    if (!s) return null
    const n = Number(s)
    return Number.isFinite(n) ? n : null
  }
  return null
}

/** `_is_numeric_string`：Python `float(s)` 是否成功（不含 inf/nan，避免与 JS Number 语义分叉） */
function isNumericString(s: string): boolean {
  return /^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/.test(s)
}

/** `_money_scalar`：依次取 rmb_amount / amount，跳过 None 与空串 */
function moneyScalar(o: Record<string, unknown>): number | null {
  for (const key of ['rmb_amount', 'amount'] as const) {
    const raw = o[key]
    if (raw === null || raw === undefined || raw === '') continue
    const n = pyFloat(raw)
    if (n !== null) return n
  }
  return null
}

/**
 * `normalize_scalar`：把变量值 / 条件期望值统一为可比较标量。
 * 金额对象 → 数值；`{hours:n}` → 数值；数组逐元素归一；字符串去空白并把
 * "true"/"false"/数字串转成对应类型。
 */
export function normalizeScalar(val: unknown): unknown {
  if (val === null || val === undefined) return null
  if (val === '') return ''
  if (typeof val === 'boolean' || typeof val === 'number') return val
  if (Array.isArray(val)) return val.map((x) => normalizeScalar(x))
  if (typeof val === 'object') {
    const o = val as Record<string, unknown>
    if ('amount' in o || 'rmb_amount' in o || 'currency' in o) return moneyScalar(o)
    if ('hours' in o) {
      const n = pyFloat(o.hours)
      // 后端转换失败时原样返回 dict（不是 None），保持一致
      return n === null ? val : n
    }
    return val
  }
  if (typeof val === 'string') {
    const s = val.trim()
    if (s.toLowerCase() === 'true') return true
    if (s.toLowerCase() === 'false') return false
    if (s !== '' && isNumericString(s)) {
      if (s.includes('.')) return Number(s)
      // Python 的 int() 不接受指数写法 → normalize_scalar 回落原串
      return /^[+-]?\d+$/.test(s) ? Number(s) : s
    }
    return s
  }
  return val
}

/** Python `a == b`（标量 / 数组 / 字典），跨类型一律不等 */
function pyEquals(a: unknown, b: unknown): boolean {
  if (a === null || b === null || a === undefined || b === undefined) {
    return (a === null || a === undefined) && (b === null || b === undefined)
  }
  if (typeof a === 'number' && typeof b === 'number') return a === b
  if (typeof a === 'string' && typeof b === 'string') return a === b
  if (Array.isArray(a) && Array.isArray(b)) {
    return a.length === b.length && a.every((x, i) => pyEquals(x, b[i]))
  }
  if (typeof a === 'object' && typeof b === 'object' && !Array.isArray(a) && !Array.isArray(b)) {
    const ka = Object.keys(a as Record<string, unknown>)
    const kb = Object.keys(b as Record<string, unknown>)
    if (ka.length !== kb.length) return false
    return ka.every((k) => k in (b as Record<string, unknown>) && pyEquals((a as Record<string, unknown>)[k], (b as Record<string, unknown>)[k]))
  }
  return false
}

/** `values_equal`：任一侧是 bool 时按布尔真值比较 */
function valuesEqual(actual: unknown, expected: unknown): boolean {
  const a = normalizeScalar(actual)
  const b = normalizeScalar(expected)
  if (typeof a === 'boolean' || typeof b === 'boolean') return Boolean(a) === Boolean(b)
  return pyEquals(a, b)
}

/**
 * 空值判定：None / 纯空白串 / 空集合。
 * **注意**：数值 0、布尔 false **不是**空值（后端口径）。
 */
export function isEmptyValue(v: unknown): boolean {
  if (v === null || v === undefined) return true
  if (typeof v === 'string') return v.trim() === ''
  if (Array.isArray(v)) return v.length === 0
  if (typeof v === 'object') return Object.keys(v as object).length === 0
  return false
}

/** `_to_float`：bool / None / 不可转的字符串 / 容器 → null */
function toFloat(val: unknown): number | null {
  if (typeof val === 'boolean' || val === null || val === undefined) return null
  return pyFloat(val)
}

/** `_between`：闭区间；expected 为 [lo,hi] / {min,max} / {lo,hi}；两端都缺 → false */
function evalBetween(actual: unknown, expected: unknown): boolean {
  let lo: unknown = null
  let hi: unknown = null
  if (Array.isArray(expected)) {
    if (expected.length === 2) {
      lo = expected[0]
      hi = expected[1]
    }
  } else if (expected && typeof expected === 'object') {
    const e = expected as Record<string, unknown>
    lo = 'min' in e ? e.min : e.lo
    hi = 'max' in e ? e.max : e.hi
  }
  lo = lo ?? null
  hi = hi ?? null
  if (lo === null && hi === null) return false
  const a = toFloat(actual)
  if (a === null) return false
  if (lo !== null) {
    const b = toFloat(lo)
    if (b === null || a < b) return false
  }
  if (hi !== null) {
    const b = toFloat(hi)
    if (b === null || a > b) return false
  }
  return true
}

/**
 * 单条规则的标量求值，与 `condition.py::eval_rule_value` 同语义。
 *
 * `listEqContains`：实际值是数组时 `eq` 是否按「包含任一」判定。
 * OA 表单条件固定用 true（多选控件勾选语义）；审批引擎流程分支用 false。
 */
export function evalRuleValue(
  op: string | undefined,
  actual: unknown,
  expected: unknown,
  listEqContains = true,
): boolean {
  const o = op || 'eq'
  const a = normalizeScalar(actual)
  const e = normalizeScalar(expected)
  if (o === 'empty') return isEmptyValue(a)
  if (o === 'not_empty') return !isEmptyValue(a)
  if (o === 'between') return evalBetween(a, e)
  if (Array.isArray(a)) {
    if (o === 'eq') return listEqContains ? a.some((x) => valuesEqual(x, e)) : pyEquals(a, e)
    if (o === 'ne') return listEqContains ? !a.some((x) => valuesEqual(x, e)) : !pyEquals(a, e)
    if (o === 'in') {
      const options = Array.isArray(e) ? e : [e]
      return a.some((x) => options.some((opt) => valuesEqual(x, opt)))
    }
    if (o === 'contains') return a.some((x) => valuesEqual(x, e))
    return false
  }
  if (o === 'gt' || o === 'gte' || o === 'lt' || o === 'lte') {
    const fa = toFloat(a)
    const fe = toFloat(e)
    if (fa === null || fe === null) return false
    if (o === 'gt') return fa > fe
    if (o === 'gte') return fa >= fe
    if (o === 'lt') return fa < fe
    return fa <= fe
  }
  if (o === 'eq') return valuesEqual(a, e)
  if (o === 'ne') return !valuesEqual(a, e)
  if (o === 'in') {
    const options = Array.isArray(e) ? e : [e]
    return options.some((opt) => valuesEqual(a, opt))
  }
  if (o === 'contains') {
    if (typeof a === 'string' && typeof e === 'string') return a.includes(e)
    return false
  }
  return false
}

/**
 * 单条条件求值：与后端 `oa/service.py::_eval_rule` 同语义。
 * `rules` 非空时本条是**条件组**，按 logic（and/or）递归求值。
 */
function evalRule(rule: OaConditionRule, data: OaFormData): boolean {
  if (rule.rules?.length) return evalRuleList(rule.rules, rule.logic ?? 'and', data)
  // 后端用 data.get(field) → 缺字段是 None（不是 undefined）
  const actual = rule.field ? (data[rule.field] ?? null) : null
  return evalRuleValue(rule.op, actual, rule.value, true)
}

function evalRuleList(rules: OaConditionRule[], logic: 'and' | 'or', data: OaFormData): boolean {
  if (!rules.length) return true
  const results = rules.map((r) => evalRule(r, data))
  return logic === 'or' ? results.some(Boolean) : results.every(Boolean)
}

/** 条件组求值：无规则视为恒真（未配置条件）。 */
export function evalConditionGroup(group: OaConditionGroup | null | undefined, data: OaFormData): boolean {
  if (!group || !group.rules?.length) return true
  return evalRuleList(group.rules, group.logic ?? 'and', data)
}

/** showWhen 不满足 → 隐藏（提交时忽略该字段）。 */
export function isFieldVisible(field: OaField, data: OaFormData): boolean {
  return evalConditionGroup(field.showWhen, data)
}

export function isFieldRequired(field: OaField, data: OaFormData): boolean {
  if (field.required) return true
  if (field.requiredWhen?.rules?.length) return evalConditionGroup(field.requiredWhen, data)
  return false
}

/** 条件只读：仅前端禁用编辑。 */
export function isFieldReadonly(field: OaField, data: OaFormData): boolean {
  if (!field.readonlyWhen?.rules?.length) return false
  return evalConditionGroup(field.readonlyWhen, data)
}

/**
 * 当前可选选项：dict 源用传入的字典选项；cascade 按父值过滤（父值不在 map 回退全选项）。
 */
export function fieldOptions(field: OaField, data: OaFormData, dictOptions?: string[]): string[] {
  let base: string[]
  if (field.optionsSource === 'dict') base = dictOptions ?? []
  else base = field.options ?? []
  const cascade = field.cascade
  if (cascade?.parent && cascade.map) {
    const parentVal = data[cascade.parent]
    const key = parentVal === null || parentVal === undefined ? '' : String(parentVal)
    const allowed = cascade.map[key]
    if (Array.isArray(allowed)) return allowed
  }
  return base
}

/* ---------- 公式表达式（type=formula） ---------- */

/** 企业微信公式写法形如「Money-a + Money-b」：控件类型前缀 + 控件标识 */
const FORMULA_PREFIX_RE = /\b(?:Money|Number|money|number)-/g
const FORMULA_IDENT_RE = /[A-Za-z_][A-Za-z0-9_]*/g
/** 聚合调用：SUM(表key.列key) / HOURS(字段key) / ROUND(expr[, digits]) —— 与后端口径一致 */
const FORMULA_SUM_RE = /\bSUM\(\s*[A-Za-z_][A-Za-z0-9_]*\s*\.\s*[A-Za-z_][A-Za-z0-9_]*\s*\)/g
const FORMULA_HOURS_RE = /\bHOURS\(\s*[A-Za-z_][A-Za-z0-9_]*\s*\)/g
/** 后端 `_ROUND_CALL_RE`：内层表达式不得含括号/逗号，位数必须是纯数字 */
const FORMULA_ROUND_RE = /\bROUND\(\s*([^,()]+?)\s*(?:,\s*(\d+)\s*)?\)/g
/** 聚合调用没被上面三条正则吃掉 → 后端 ast 里会留下非 `_v` 的 Call → 整体不可求值 */
const RESIDUAL_AGG_RE = /\b(?:SUM|HOURS|ROUND)\s*\(/

/** 公式引用的控件标识（去重，保持出现顺序）；聚合调用内部标识不计入 */
export function formulaRefs(expr: string | undefined): string[] {
  if (!expr) return []
  let src = expr.replace(FORMULA_PREFIX_RE, '')
  src = src.replace(FORMULA_SUM_RE, ' ').replace(FORMULA_HOURS_RE, ' ')
  src = src.replace(/\bROUND\s*\(/gi, '(')
  const refs: string[] = []
  for (const m of src.matchAll(FORMULA_IDENT_RE)) {
    const name = m[0]
    if (!refs.includes(name)) refs.push(name)
  }
  return refs
}

/** 明细表某列求和（与后端 _sum_of_column 一致）：无表 → null；出现不可转数字的单元格 → null */
export function sumOfColumn(data: OaFormData, tableKey: string, colKey: string): number | null {
  const rows = data[tableKey]
  if (!Array.isArray(rows)) return null
  let total = 0
  let found = false
  for (const row of rows) {
    // 后端 isinstance(row, dict)：数组 / 标量行直接跳过
    if (!row || typeof row !== 'object' || Array.isArray(row)) continue
    let cell = (row as Record<string, unknown>)[colKey]
    // 后端先判「跳过」再拆金额对象，顺序不能反
    if (typeof cell === 'boolean' || cell === null || cell === undefined || cell === '') continue
    if (cell && typeof cell === 'object' && !Array.isArray(cell)) {
      const money = cell as Record<string, unknown>
      // 后端 dict.get(key, default)：键存在即取该值（哪怕是 None），不做 ?? 兜底
      cell = 'rmb_amount' in money ? money.rmb_amount : money.amount
    }
    const n = pyFloat(cell)
    if (n === null) return null
    total += n
    found = true
  }
  return found ? total : 0
}

/** 时间解析（与后端 _parse_datetime 一致）：支持 `YYYY-MM-DD`、`YYYY-MM-DD HH:mm`、`YYYY-MM-DD HH:mm:ss` */
function parseDateTime(v: unknown): number | null {
  if (typeof v !== 'string') return null
  const raw = v.trim().replace(/\//g, '-')
  if (!raw) return null
  // Python strptime 的 %m/%d/%H/%M/%S 接受 1~2 位数字
  const m = /^(\d{4})-(\d{1,2})-(\d{1,2})(?: (\d{1,2}):(\d{1,2})(?::(\d{1,2}))?)?$/.exec(raw)
  if (!m) return null
  const y = Number(m[1])
  const mo = Number(m[2])
  const d = Number(m[3])
  const hh = Number(m[4] ?? 0)
  const mm = Number(m[5] ?? 0)
  const ss = Number(m[6] ?? 0)
  const ts = Date.UTC(y, mo - 1, d, hh, mm, ss)
  if (!Number.isFinite(ts)) return null
  const dtObj = new Date(ts)
  // 拦截 Date.UTC 的日期溢出（如 2 月 31 日顺推 3 月、25 时顺推次日），与 Python strptime 同口径
  if (
    dtObj.getUTCFullYear() !== y ||
    dtObj.getUTCMonth() !== mo - 1 ||
    dtObj.getUTCDate() !== d ||
    dtObj.getUTCHours() !== hh ||
    dtObj.getUTCMinutes() !== mm ||
    dtObj.getUTCSeconds() !== ss
  ) {
    return null
  }
  return ts
}

/** 假勤时长（小时）归一：数值 / {hours:n} / {start,end} / [start,end]（与后端 _hours_of 一致） */
export function hoursOf(value: unknown): number | null {
  if (value === null || value === undefined || typeof value === 'boolean') return null
  if (typeof value === 'number') return Number.isFinite(value) ? value : null
  if (typeof value === 'object') {
    if (Array.isArray(value)) {
      if (value.length !== 2) return null
      const s = parseDateTime(value[0])
      const e = parseDateTime(value[1])
      if (s === null || e === null || e < s) return null
      return (e - s) / 3600000
    }
    const obj = value as Record<string, unknown>
    // 后端 float(value["hours"]) 失败 → None（不是 0）
    if ('hours' in obj) return pyFloat(obj.hours)
    if (!obj.start || !obj.end) return null
    const s = parseDateTime(obj.start)
    const e = parseDateTime(obj.end)
    if (s === null || e === null || e < s) return null
    return (e - s) / 3600000
  }
  return null
}

type Token =
  | { kind: 'num'; value: number }
  | { kind: 'ident'; value: string }
  | { kind: 'op'; value: string }

function tokenize(src: string): Token[] | null {
  const tokens: Token[] = []
  let i = 0
  while (i < src.length) {
    const ch = src[i]!
    if (/\s/.test(ch)) {
      i += 1
      continue
    }
    if (/[0-9]/.test(ch)) {
      const m = /^[0-9]*\.?[0-9]+/.exec(src.slice(i))
      if (!m) return null
      tokens.push({ kind: 'num', value: Number(m[0]) })
      i += m[0].length
      continue
    }
    if (/[A-Za-z_]/.test(ch)) {
      const m = /^[A-Za-z_][A-Za-z0-9_]*/.exec(src.slice(i))
      if (!m) return null
      tokens.push({ kind: 'ident', value: m[0] })
      i += m[0].length
      continue
    }
    if ('+-*/(),.'.includes(ch)) {
      tokens.push({ kind: 'op', value: ch })
      i += 1
      continue
    }
    return null
  }
  return tokens
}

/**
 * 公式求值：只允许 + - * /、括号、数字与本表字段引用，外加聚合 SUM()/HOURS()。
 * 语义与后端 app/modules/oa/service.py::_eval_formula 一致：
 * 引用字段不存在 → 整体不可求值（null）；字段值非数字 → 按 0 计。
 */
export function evalFormula(expr: string | undefined, data: OaFormData): number | null {
  if (!expr || !expr.trim()) return null
  const src = expr
    .replace(FORMULA_PREFIX_RE, '')
    .replace(/[×÷]/g, (c) => (c === '×' ? '*' : '/'))
    .replace(/－/g, '-') // scan-literal-ignore：正则里的全角字符是输入分隔符/运算符，不是界面文案
    .replace(/＋/g, '+') // scan-literal-ignore：正则里的全角字符是输入分隔符/运算符，不是界面文案
  // 后端先按三条正则抽聚合；抽不掉的 SUM/HOURS/ROUND 会变成非 `_v` 的 Call → 整体 None
  const residual = src
    .replace(FORMULA_ROUND_RE, ' ')
    .replace(FORMULA_SUM_RE, ' ')
    .replace(FORMULA_HOURS_RE, ' ')
  if (RESIDUAL_AGG_RE.test(residual)) return null
  const tokens = tokenize(src)
  if (!tokens || !tokens.length) return null
  let pos = 0

  const peek = () => tokens[pos]
  const eat = (value: string) => {
    const tk = tokens[pos]
    if (tk && tk.kind === 'op' && tk.value === value) {
      pos += 1
      return true
    }
    return false
  }
  const eatIdent = (): string | null => {
    const tk = tokens[pos]
    if (tk && tk.kind === 'ident') {
      pos += 1
      return tk.value
    }
    return null
  }

  function parseExpr(): number | null {
    let left = parseTerm()
    if (left === null) return null
    for (;;) {
      if (eat('+')) {
        const right = parseTerm()
        if (right === null) return null
        left += right
      } else if (eat('-')) {
        const right = parseTerm()
        if (right === null) return null
        left -= right
      } else break
    }
    return left
  }

  function parseTerm(): number | null {
    let left = parseFactor()
    if (left === null) return null
    for (;;) {
      if (eat('*')) {
        const right = parseFactor()
        if (right === null) return null
        left *= right
      } else if (eat('/')) {
        const right = parseFactor()
        if (right === null) return null
        if (right === 0) return null
        left /= right
      } else break
    }
    return left
  }

  function parseFactor(): number | null {
    if (eat('-')) {
      const v = parseFactor()
      return v === null ? null : -v
    }
    if (eat('+')) return parseFactor()
    return parsePrimary()
  }

  function parsePrimary(): number | null {
    const tk = peek()
    if (!tk) return null
    if (tk.kind === 'num') {
      pos += 1
      return tk.value
    }
    if (tk.kind === 'ident') {
      if (tk.value === 'ROUND') {
        pos += 1
        if (!eat('(')) return null
        const value = parseExpr()
        if (value === null) return null
        let digits = 0
        if (eat(',')) {
          const parsedDigits = parseExpr()
          if (parsedDigits === null) return null
          digits = parsedDigits
        }
        if (!eat(')')) return null
        return roundHalfEven(value, Math.trunc(digits))
      }
      // 聚合：SUM(表key.列key) / HOURS(字段key)
      if (tk.value === 'SUM' || tk.value === 'HOURS') {
        pos += 1
        if (!eat('(')) return null
        const first = eatIdent()
        if (first === null) return null
        let second: string | null = null
        if (eat('.')) {
          second = eatIdent()
          if (second === null) return null
        }
        if (!eat(')')) return null
        if (tk.value === 'SUM') {
          if (second === null) return null
          return sumOfColumn(data, first, second)
        }
        return hoursOf(data[first])
      }
      pos += 1
      // 后端只把 data 里存在的标识替换成 _v(...)，其余标识留在 AST 里 → NameError → None
      if (!(tk.value in data)) return null
      let raw = data[tk.value]
      if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
        const money = raw as Record<string, unknown>
        // 后端 val.get("rmb_amount", val.get("amount"))：键存在即取该值，不做 ?? 兜底
        raw = 'rmb_amount' in money ? money.rmb_amount : money.amount
      }
      if (typeof raw === 'boolean') return 0
      // 后端 float() 失败 → 0.0
      const n = pyFloat(raw)
      return n === null ? 0 : n
    }
    if (tk.kind === 'op' && tk.value === '(') {
      pos += 1
      const v = parseExpr()
      if (v === null) return null
      if (!eat(')')) return null
      return v
    }
    return null
  }

  const result = parseExpr()
  if (result === null) return null
  if (pos !== tokens.length) return null
  return Number.isFinite(result) ? result : null
}

/**
 * 公式是否「配了表达式但求不出值」。
 *
 * 后端 `_compute_formulas` 现在对这种情况**抛 62003 拒绝提交**（P1-47，不再静默跳过），
 * 前端必须同口径：提交前拦下并报错，而不是把旧值原样提交上去然后吃一个 62003。
 * 未配置表达式（空串）不算错误 —— 后端同样跳过。
 */
export function isFormulaBroken(expr: string | undefined, data: OaFormData): boolean {
  const e = (expr ?? '').trim()
  if (!e) return false
  return evalFormula(e, data) === null
}

/** 半天/整天请假天数计算 —— 与后端 `oa/service.py::_apply_auto_days` 严格同口径 */
export function calcLeaveDays(
  start: string | null | undefined,
  end: string | null | undefined,
  halfDay: boolean,
  countWorkdays: boolean,
  startHalf = 'am',
  endHalf = 'pm',
): number | null {
  if (!start || !end) return null
  const startDate = new Date(`${start.slice(0, 10)}T00:00:00`)
  const endDate = new Date(`${end.slice(0, 10)}T00:00:00`)
  if (Number.isNaN(startDate.getTime()) || Number.isNaN(endDate.getTime()) || endDate < startDate) return null
  let days: number
  if (countWorkdays) {
    days = 0
    const cursor = new Date(startDate)
    while (cursor <= endDate) {
      const dow = cursor.getDay()
      if (dow !== 0 && dow !== 6) days += 1
      cursor.setDate(cursor.getDate() + 1)
    }
  } else {
    days = Math.floor((endDate.getTime() - startDate.getTime()) / 86400000) + 1
  }
  if (halfDay) {
    if (startHalf === 'pm') days -= 0.5
    if (endHalf === 'am') days -= 0.5
  }
  return Math.max(0, Math.round(days * 10) / 10)
}
