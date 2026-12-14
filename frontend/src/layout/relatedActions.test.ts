import { describe, expect, it } from 'vitest'
import { buildMenuIndex, resolveRelated } from './relatedActions'
import type { MenuNode } from '@/api/types'

function leaf(id: number, path: string, name: string): MenuNode {
  return {
    id,
    parentId: 0,
    name,
    titleKey: `menu.${name}`,
    path,
    componentKey: '',
    icon: '',
    permission: '',
    menuType: 'menu',
    sort: id,
    visible: 1,
  }
}

function dir(id: number, name: string, children: MenuNode[]): MenuNode {
  return {
    id,
    parentId: 0,
    name,
    titleKey: `menu.${name}`,
    path: '',
    componentKey: '',
    icon: '',
    permission: '',
    menuType: 'dir',
    sort: id,
    visible: 1,
    children,
  }
}

const menus: MenuNode[] = [
  dir(1, 'BizSystem', [leaf(11, '/projects', 'Projects')]),
  dir(2, 'ModelCenter', [
    dir(21, 'McDigitalAsset', [
      leaf(211, '/modelcenter/asset-files', 'AssetFiles'),
      leaf(212, '/modelcenter/cam-toolpaths', 'CamToolpaths'),
    ]),
    dir(22, 'McMes', [leaf(221, '/modelcenter/work-orders', 'WorkOrders')]),
  ]),
]

describe('related actions resolution', () => {
  it('returns cross-domain targets grouped by zone', () => {
    const groups = resolveRelated('/modelcenter/asset-files', menus)
    expect(groups.map((g) => g.zone.name)).toEqual(['BizSystem', 'ModelCenter'])
    expect(groups[0]?.items.map((i) => i.path)).toEqual(['/projects'])
    expect(groups[1]?.items.map((i) => i.path)).toEqual(['/modelcenter/work-orders'])
  })

  it('detail deep link hits the same rule', () => {
    const groups = resolveRelated('/modelcenter/asset-files/12', menus)
    expect(groups.length).toBeGreaterThan(0)
  })

  it('skips targets that are not visible (no permission / retired)', () => {
    const groups = resolveRelated('/modelcenter/cam-toolpaths', menus)
    const paths = groups.flatMap((g) => g.items.map((i) => i.path))
    expect(paths).not.toContain('/modelcenter/inspections')
    expect(paths).toContain('/projects')
  })

  it('returns empty when no rule matches', () => {
    expect(resolveRelated('/workbench', menus)).toEqual([])
  })

  it('never lists the current page itself', () => {
    const groups = resolveRelated('/projects', menus)
    const paths = groups.flatMap((g) => g.items.map((i) => i.path))
    expect(paths).not.toContain('/projects')
  })

  it('index only collects visible leaves', () => {
    const hidden = dir(3, 'Hidden', [{ ...leaf(31, '/hidden/page', 'HiddenPage'), visible: 0 }])
    const index = buildMenuIndex([...menus, hidden])
    expect(index.has('/hidden/page')).toBe(false)
    expect(index.has('/projects')).toBe(true)
  })
})
