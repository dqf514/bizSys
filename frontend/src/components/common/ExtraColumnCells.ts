import { Fragment, defineComponent, h, isVNode, type PropType, type VNode } from 'vue'

function flattenNodes(nodes: VNode[]): VNode[] {
  const out: VNode[] = []
  for (const n of nodes) {
    if (!isVNode(n)) continue
    if (n.type === Fragment && Array.isArray(n.children)) {
      out.push(...flattenNodes(n.children as VNode[]))
    } else {
      out.push(n)
    }
  }
  return out
}

/**
 * 移动卡片行操作兜底：把桌面 `#extraColumns` 里的 `<el-table-column>` 默认插槽按当前行渲染出来，
 * 让只在 `#extraColumns` 写 ActionBar、未写 `#cardFooter` 的列表在手机上不丢操作。
 */
export const ExtraColumnCells = defineComponent({
  name: 'ExtraColumnCells',
  props: {
    nodes: { type: Array as PropType<VNode[]>, default: () => [] },
    row: { type: Object as PropType<Record<string, unknown>>, required: true },
    index: { type: Number, default: 0 },
  },
  setup(props) {
    return () => {
      const cells: VNode[] = []
      for (const vn of flattenNodes(props.nodes)) {
        if ((vn.props as Record<string, unknown> | null)?.type === 'selection') continue
        const children = vn.children as { default?: (scope: Record<string, unknown>) => unknown } | null
        const def = children && typeof children.default === 'function' ? children.default : null
        if (!def) continue
        const rendered = def({ row: props.row, $index: props.index })
        cells.push(h('div', { class: 'card-extra-cell' }, [rendered as VNode]))
      }
      if (!cells.length) return null
      return h('div', { class: 'card-extra-cols' }, cells)
    }
  },
})

export default ExtraColumnCells
