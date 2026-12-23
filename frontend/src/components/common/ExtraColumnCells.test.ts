import { h } from 'vue'
import { mount } from '@vue/test-utils'
import { ElTableColumn } from 'element-plus'
import { describe, expect, it } from 'vitest'
import { ExtraColumnCells } from './ExtraColumnCells'

describe('ExtraColumnCells mobile fallback', () => {
  it('renders default column slots for current row and skips selection columns', () => {
    const colSel = h(
      ElTableColumn,
      { type: 'selection' },
      { default: () => [h('button', { class: 'sel-btn' }, 'select')] },
    )
    const colAct = h(
      ElTableColumn,
      { label: 'actions' },
      {
        default: (scope: { row: { name: string } }) => [
          h('button', { class: 'row-act' }, `edit-${scope.row.name}`),
        ],
      },
    )

    const wrapper = mount(ExtraColumnCells, {
      props: { nodes: [colSel, colAct], row: { name: 'alpha' } },
    })
    expect(wrapper.find('.sel-btn').exists()).toBe(false)
    expect(wrapper.find('.row-act').exists()).toBe(true)
    expect(wrapper.find('.row-act').text()).toBe('edit-alpha')
  })
})
