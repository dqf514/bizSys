import { beforeAll, beforeEach, describe, expect, it } from 'vitest'
import {
  buildNavIndex,
  collectNavEntries,
  matchNav,
  preloadNavPinyin,
  readVisits,
  recentItems,
  recordVisit,
  scoreNavItem,
} from './useNavSearch'
import type { MenuNode } from '@/api/types'

beforeAll(async () => {
  await preloadNavPinyin()
})

function node(partial: Partial<MenuNode> & { id: number; name: string }): MenuNode {
  return {
    parentId: null,
    titleKey: '',
    path: '',
    componentKey: '',
    icon: '',
    permission: '',
    menuType: 'menu',
    sort: 0,
    visible: 1,
    ...partial,
  }
}

const titleOf = (n: MenuNode) => n.titleKey || n.name
const noAlias = () => []

const customers = node({ id: 1, name: 'Customers', titleKey: '客户', path: '/crm/customers' }) // scan-literal-ignore
const contracts = node({ id: 2, name: 'Contracts', titleKey: '客户合同', path: '/contract/contracts' }) // scan-literal-ignore
const quotations = node({ id: 3, name: 'Quotations', titleKey: '报价', path: '/sales/quotations' }) // scan-literal-ignore
const projectQuotes = node({ id: 4, name: 'ProjectQuotes', titleKey: '报价', path: '/project/quotes' }) // scan-literal-ignore
const hidden = node({ id: 5, name: 'Hidden', titleKey: '隐藏页', path: '/hidden', visible: 0 }) // scan-literal-ignore
const workbench = node({ id: 6, name: 'Workbench', titleKey: '工作台', path: '/workbench' }) // scan-literal-ignore

const bizZone = node({
  id: 100,
  name: 'BizSystem',
  titleKey: '业务中心', // scan-literal-ignore
  menuType: 'dir',
  children: [customers, contracts, hidden],
})
const salesZone = node({
  id: 101,
  name: 'SalesSystem',
  titleKey: '销售中心', // scan-literal-ignore
  menuType: 'dir',
  children: [quotations],
})
const projectZone = node({
  id: 102,
  name: 'Project',
  titleKey: '业务中心', // scan-literal-ignore
  menuType: 'dir',
  children: [projectQuotes],
})

function build(aliasOf: (name: string) => string[] = noAlias) {
  const entries = collectNavEntries([workbench], [bizZone, salesZone, projectZone], null, titleOf)
  return buildNavIndex(entries, titleOf, aliasOf)
}

describe('collectNavEntries', () => {
  it('skips visible=0 menus and carries the zone title', () => {
    const entries = collectNavEntries([workbench], [bizZone], null, titleOf)
    expect(entries.map((e) => e.node.name)).toEqual(['Workbench', 'Customers', 'Contracts'])
    expect(entries.find((e) => e.node.name === 'Customers')?.zone).toBe('业务中心') // scan-literal-ignore
    expect(entries.find((e) => e.node.name === 'Workbench')?.zone).toBe('')
  })

  it('includes the system zone as well', () => {
    const sys = node({ id: 200, name: 'System', titleKey: '系统管理', menuType: 'dir', children: [customers] }) // scan-literal-ignore
    const entries = collectNavEntries([], [], sys, titleOf)
    expect(entries).toHaveLength(1)
    expect(entries[0]!.zone).toBe('系统管理') // scan-literal-ignore
  })
})

describe('buildNavIndex', () => {
  it('builds full pinyin + initials and drops dirs without a path', () => {
    const index = build()
    const contract = index.find((i) => i.name === 'Contracts')
    expect(contract?.full).toBe('kehuhetong')
    expect(contract?.first).toBe('khht')
    expect(index.some((i) => i.name === 'BizSystem')).toBe(false)
  })
})

describe('scoreNavItem / matchNav', () => {
  it('matches by pinyin initials (ties break on shorter title)', () => {
    const index = build()
    const hits = matchNav(index, 'kh')
    // 客户 / 客户合同 的首字母都以 kh 开头 → 同分，短标题（更贴近输入的完整概念）排前
    expect(hits.map((h) => h.name)).toEqual(['Customers', 'Contracts']) // scan-literal-ignore
  })

  it('matches uniquely when the initials are typed in full', () => {
    const index = build()
    expect(matchNav(index, 'khht')[0]!.name).toBe('Contracts')
  })

  it('matches by full pinyin', () => {
    const index = build()
    expect(matchNav(index, 'kehuhetong')[0]!.name).toBe('Contracts')
  })

  it('matches by alias (disambiguates same-named concepts)', () => {
    const index = build((name) =>
      name === 'Quotations' ? ['客户报价', '对外报价'] : name === 'ProjectQuotes' ? ['项目报价'] : [], // scan-literal-ignore
    )
    expect(matchNav(index, '对外报价')[0]!.name).toBe('Quotations') // scan-literal-ignore
    expect(matchNav(index, '项目报价')[0]!.name).toBe('ProjectQuotes') // scan-literal-ignore
  })

  it('ranks exact > prefix > substring > alias > pinyin > path > zone', () => {
    const item = {
      id: 1,
      name: 'X',
      title: '客户合同', // scan-literal-ignore
      zone: '业务中心', // scan-literal-ignore
      path: '/contract/contracts',
      aliases: ['合同台账'], // scan-literal-ignore
      full: 'kehuhetong',
      first: 'khht',
    }
    expect(scoreNavItem(item, '客户合同')).toBe(100) // scan-literal-ignore
    expect(scoreNavItem(item, '客户')).toBe(90) // scan-literal-ignore
    expect(scoreNavItem(item, '户合')).toBe(80) // scan-literal-ignore
    expect(scoreNavItem(item, '合同台账')).toBe(78) // scan-literal-ignore
    expect(scoreNavItem(item, 'kehu')).toBe(60)
    expect(scoreNavItem(item, 'hht')).toBe(30)
    expect(scoreNavItem(item, 'contracts')).toBe(20)
    expect(scoreNavItem(item, '业务')).toBe(15) // scan-literal-ignore
    expect(scoreNavItem(item, '完全不存在')).toBe(0) // scan-literal-ignore
  })

  it('matches by path (remembering the English route works)', () => {
    const index = build()
    expect(matchNav(index, '/sales/quotations')[0]!.name).toBe('Quotations')
  })

  it('searching a zone name lists its pages', () => {
    const index = build()
    const hits = matchNav(index, '销售中心') // scan-literal-ignore
    expect(hits.map((h) => h.name)).toContain('Quotations')
  })

  it('returns everything for an empty keyword', () => {
    const index = build()
    expect(matchNav(index, '   ')).toHaveLength(index.length)
  })

  it('breaks ties by visit count', () => {
    const index = build()
    const hits = matchNav(index, '报价', { '/project/quotes': { n: 9, at: 1 } }) // scan-literal-ignore
    expect(hits.map((h) => h.name)).toEqual(['ProjectQuotes', 'Quotations'])
  })

  it('truncates to the limit', () => {
    const index = build()
    expect(matchNav(index, '', {}, 2)).toHaveLength(2)
  })
})

describe('recentItems', () => {
  it('orders by recency and keeps only pages still in the index', () => {
    const index = build()
    const recents = recentItems(index, {
      '/workbench': { n: 1, at: 10 },
      '/crm/customers': { n: 2, at: 20 },
      '/gone': { n: 3, at: 30 },
    })
    expect(recents.map((r) => r.path)).toEqual(['/crm/customers', '/workbench'])
  })
})

describe('recordVisit / readVisits', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('accumulates the count and refreshes the timestamp', () => {
    recordVisit('/workbench')
    recordVisit('/workbench')
    const visits = readVisits()
    expect(visits['/workbench']!.n).toBe(2)
    expect(visits['/workbench']!.at).toBeGreaterThan(0)
  })

  it('survives dirty data: invalid JSON falls back to an empty map', () => {
    localStorage.setItem('bs.navVisits', '{not json')
    expect(readVisits()).toEqual({})
    localStorage.setItem('bs.navVisits', '[]')
    expect(readVisits()).toEqual({})
  })

  it('evicts the least recent entries past the limit', () => {
    for (let i = 0; i < 230; i++) recordVisit(`/p${i}`)
    const visits = readVisits()
    expect(Object.keys(visits)).toHaveLength(200)
    expect(visits['/p229']).toBeDefined()
    expect(visits['/p0']).toBeUndefined()
  })
})
