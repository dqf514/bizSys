/**
 * 项目甘特行排序与层级缩进（纯逻辑，单测覆盖）。
 *
 * 层级判定（按 `wbsCode`）：
 * - 点分编码：`1.1` / `1.1.2` → 父级是去掉最后一段且在同级列表里真实存在的编码；
 * - 4 位数字编码（如 `0100` 一级、`0101` 为 `0100` 的子级）：后两位非 `00` 时，若同前缀 `xx00`
 *   存在则挂到它下面；
 * - 无 `wbsCode` 的行：按 `seq` 排在同级末尾，层级为 1。
 *
 * 排序按「父在子前、同父相邻、同级按 WBS 编码自然顺序（无编码按 seq）」——不再按开始日期排序，
 * 避免插入的 `0101` 因开始日期晚于 `0200` 而插到 `0200` 后面，打乱层级归属。
 */
import type { ProjectTask } from '@/api/types'

const DAY = 24 * 3600 * 1000

export interface GanttRowModel {
  item: ProjectTask
  start: number
  end: number
  label: string
  /** 1 = 顶层；2 = 子层（向右缩进 2 字符）…… */
  level: number
}

function parseTime(v: string | undefined | null): number {
  if (!v) return NaN
  const ts = new Date(v.replace(' ', 'T')).getTime()
  return Number.isNaN(ts) ? NaN : ts
}

/** 缩进（单位：字符 em）——同一层级一致，每深一层向右 2 字符 */
export function indentEm(level: number): number {
  return Math.max(0, (Math.max(1, level) - 1) * 2)
}

export function compareWbsCode(a: string, b: string): number {
  const na = (a || '').trim()
  const nb = (b || '').trim()
  if (na === nb) return 0
  const segA = na.split(/[./_-]/)
  const segB = nb.split(/[./_-]/)
  const len = Math.max(segA.length, segB.length)
  for (let i = 0; i < len; i++) {
    const x = segA[i]
    const y = segB[i]
    if (x === y) continue
    if (x === undefined) return -1
    if (y === undefined) return 1
    if (/^\d+$/.test(x) && /^\d+$/.test(y)) {
      const nx = Number(x)
      const ny = Number(y)
      if (nx !== ny) return nx - ny
    }
    return x < y ? -1 : 1
  }
  return na < nb ? -1 : 1
}

function candidateParentCode(code: string, allCodes: Set<string>): string | undefined {
  const c = (code || '').trim()
  if (!c) return undefined
  if (c.includes('.')) {
    const segs = c.split('.')
    for (let i = segs.length - 1; i >= 1; i--) {
      const parent = segs.slice(0, i).join('.')
      if (allCodes.has(parent)) return parent
    }
    return undefined
  }
  if (/^\d{4}$/.test(c) && c.slice(2) !== '00') {
    const parent = `${c.slice(0, 2)}00`
    if (allCodes.has(parent)) return parent
  }
  return undefined
}

interface Node {
  row: GanttRowModel
  code: string
  parent: Node | null
}

export function buildGanttRows(items: ProjectTask[]): { rows: GanttRowModel[]; noDateCount: number } {
  const raw: { item: ProjectTask; start: number; end: number }[] = []
  let noDateCount = 0
  for (const it of items) {
    const start = parseTime(it.startDate)
    if (Number.isNaN(start)) {
      noDateCount += 1
      continue
    }
    let end = parseTime(it.endDate)
    if (Number.isNaN(end) || end < start) end = start + DAY
    raw.push({ item: it, start, end })
  }

  const nodes: Node[] = raw.map((r) => {
    const name = r.item.taskName || r.item.taskNo || '-'
    return {
      row: {
        item: r.item,
        start: r.start,
        end: r.end,
        label: r.item.wbsCode ? `${r.item.wbsCode} ${name}` : name,
        level: 1,
      },
      code: (r.item.wbsCode || '').trim(),
      parent: null,
    }
  })

  const byCode = new Map<string, Node>()
  for (const n of nodes) {
    if (n.code && !byCode.has(n.code)) byCode.set(n.code, n)
  }
  const allCodes = new Set(byCode.keys())

  // 先记录父引用，再做环检测（理论上父码更短不会成环，重复编码/脏数据下兜底）
  const rawParent = new Map<Node, Node | null>()
  for (const n of nodes) {
    const pCode = candidateParentCode(n.code, allCodes)
    const p = pCode ? (byCode.get(pCode) ?? null) : null
    rawParent.set(n, p && p !== n ? p : null)
  }
  for (const n of nodes) {
    const parent = rawParent.get(n) ?? null
    const seen = new Set<Node>([n])
    let cur = parent
    let cycle = false
    while (cur) {
      if (seen.has(cur)) {
        cycle = true
        break
      }
      seen.add(cur)
      cur = rawParent.get(cur) ?? null
    }
    n.parent = cycle ? null : parent
  }

  const roots: Node[] = []
  const childrenOf = new Map<Node, Node[]>()
  for (const n of nodes) {
    if (!n.parent) roots.push(n)
    else {
      const arr = childrenOf.get(n.parent) ?? []
      arr.push(n)
      childrenOf.set(n.parent, arr)
    }
  }

  const cmp = (a: Node, b: Node): number => {
    const ac = a.code
    const bc = b.code
    if (ac && bc) {
      const c = compareWbsCode(ac, bc)
      if (c !== 0) return c
    } else if (ac !== bc) {
      return ac ? -1 : 1
    }
    const sa = Number(a.row.item.seq ?? 0)
    const sb = Number(b.row.item.seq ?? 0)
    if (sa !== sb) return sa - sb
    return a.row.item.id - b.row.item.id
  }

  roots.sort(cmp)
  for (const arr of childrenOf.values()) arr.sort(cmp)

  const out: GanttRowModel[] = []
  const visited = new Set<Node>()
  function walk(n: Node, level: number) {
    if (visited.has(n)) return
    visited.add(n)
    n.row.level = level
    out.push(n.row)
    for (const child of childrenOf.get(n) ?? []) walk(child, level + 1)
  }
  for (const r of roots) walk(r, 1)

  // 兜底（极端循环引用时未访问到的节点按一级追加）
  for (const n of nodes) if (!visited.has(n)) out.push(n.row)

  return { rows: out, noDateCount }
}
