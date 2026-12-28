import { describe, expect, it } from 'vitest'
import type { ProjectTask } from '@/api/types'
import { buildGanttRows, compareWbsCode, indentEm } from './ganttModel'

let nextId = 1

function task(wbsCode: string, startDate: string, extra: Partial<ProjectTask> = {}): ProjectTask {
  return {
    id: nextId++,
    taskId: null,
    taskNo: '',
    taskName: `Task ${wbsCode}`,
    seq: 0,
    groupCode: '',
    ownerId: null,
    ownerName: '',
    startDate,
    endDate: startDate,
    progress: 0,
    milestone: false,
    weight: 1,
    status: 'pending',
    dependsOn: '',
    source: 'manual',
    remark: '',
    wbsCode,
    phase: '',
    isCritical: false,
    gate: false,
    autoDocs: [],
    templateCode: '',
    actualDate: '',
    actualManHours: 0,
    actualCncHours: 0,
    suggestedManHours: 0,
    suggestedCncHours: 0,
    lastProgressAt: '',
    lastProgressBy: '',
    lastUpdateAt: '',
    lastUpdateBy: '',
    ...extra,
  }
}

describe('project gantt hierarchy and ordering', () => {
  it('groups 4-digit child code right under its parent regardless of start dates', () => {
    const items = [
      task('0100', '2026-01-10'),
      task('0200', '2026-01-15'),
      task('0101', '2026-01-20', { taskName: 'CAS Review' }),
      task('0300', '2026-01-25'),
    ]
    const { rows } = buildGanttRows(items)
    expect(rows.map((r) => r.item.wbsCode)).toEqual(['0100', '0101', '0200', '0300'])
    expect(rows.map((r) => r.level)).toEqual([1, 2, 1, 1])
    expect(indentEm(rows[0]!.level)).toBe(0)
    expect(indentEm(rows[1]!.level)).toBe(2)
  })

  it('aligns same-level items and orders dotted codes by hierarchy', () => {
    const items = [
      task('1.2', '2026-01-02'),
      task('1', '2026-01-05'),
      task('1.1', '2026-01-06'),
      task('1.1.1', '2026-01-01'),
      task('2', '2026-01-03'),
    ]
    const { rows } = buildGanttRows(items)
    expect(rows.map((r) => r.item.wbsCode)).toEqual(['1', '1.1', '1.1.1', '1.2', '2'])
    expect(rows.map((r) => r.level)).toEqual([1, 2, 3, 2, 1])
    expect(indentEm(3)).toBe(4)
  })

  it('keeps uncoded items after coded siblings ordered by seq and counts undated rows', () => {
    const items = [
      task('', '2026-01-03', { seq: 2 }),
      task('0100', '2026-01-05'),
      task('', '2026-01-04', { seq: 1 }),
      task('0200', ''),
    ]
    const { rows, noDateCount } = buildGanttRows(items)
    expect(noDateCount).toBe(1)
    expect(rows.map((r) => r.item.wbsCode || `seq:${r.item.seq}`)).toEqual(['0100', 'seq:1', 'seq:2'])
    expect(rows.every((r) => r.level === 1)).toBe(true)
  })

  it('does not break on duplicate or orphan codes', () => {
    const items = [
      task('0101', '2026-01-03'), // 0100 not present -> root level 1
      task('0100', '2026-01-01'),
      task('0100', '2026-01-02'), // duplicate code must not drop rows
    ]
    const { rows } = buildGanttRows(items)
    expect(rows).toHaveLength(3)
  })

  it('compares wbs codes numerically per segment', () => {
    expect(compareWbsCode('0100', '0101')).toBeLessThan(0)
    expect(compareWbsCode('2', '10')).toBeLessThan(0)
    expect(compareWbsCode('1.2', '1.10')).toBeLessThan(0)
  })
})
