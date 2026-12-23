import { h } from 'vue'
import { createI18n } from 'vue-i18n'
import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import commonZh from '@/locales/zh-CN/common.json'
import { useListPage } from './useListPage'

function makeI18n() {
  return createI18n({ legacy: false, locale: 'zh-CN', messages: { 'zh-CN': { common: commonZh } } })
}

describe('useListPage race and error retention', () => {
  it('ignores stale response and keeps previous items on transient error', async () => {
    const resolvers: Array<(v: { items: string[]; total: number }) => void> = []
    const fetchFn = vi.fn(
      () =>
        new Promise<{ items: string[]; total: number }>((resolve) => {
          resolvers.push(resolve)
        }),
    )
    let list!: ReturnType<typeof useListPage<string>>
    const Comp = {
      setup() {
        list = useListPage<string>({ fetch: fetchFn, autoLoad: false })
        return () => h('div')
      },
    }
    const wrapper = mount(Comp, { global: { plugins: [makeI18n()] } })
    try {
      const p1 = list.load()
      const p2 = list.load()
      resolvers[1]!({ items: ['new'], total: 1 })
      await p2
      resolvers[0]!({ items: ['old'], total: 99 })
      await p1
      expect(list.items.value).toEqual(['new'])
      expect(list.total.value).toBe(1)
      expect(list.loading.value).toBe(false)

      fetchFn.mockRejectedValueOnce(new Error('network down'))
      await list.load()
      expect(list.items.value).toEqual(['new'])
      expect(list.total.value).toBe(1)
      expect(list.error.value).toContain('network down')
    } finally {
      wrapper.unmount()
    }
  })
})
