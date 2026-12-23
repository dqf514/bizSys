import { createI18n } from 'vue-i18n'
import { mount } from '@vue/test-utils'
import { beforeAll, describe, expect, it, vi } from 'vitest'
import commonZh from '@/locales/zh-CN/common.json'
import { ElButton, ElDatePicker, ElForm, ElFormItem, ElInput, ElOption, ElSelect } from 'element-plus'

const mobileFlag = vi.hoisted(() => ({ value: true }))
vi.mock('@/composables/useIsMobile', () => ({
  useIsMobile: () => ({ isMobile: mobileFlag }),
}))

import SearchBar from './SearchBar.vue'

beforeAll(() => {
  if (!globalThis.ResizeObserver) {
    globalThis.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver
  }
})

function mountBar() {
  const i18n = createI18n({ legacy: false, locale: 'zh-CN', messages: { 'zh-CN': { common: commonZh } } })
  return mount(SearchBar, {
    props: {
      fields: [
        { key: 'q', labelKey: 'common.action.search' },
        { key: 'status', labelKey: 'common.action.search', type: 'select' },
        { key: 'code', labelKey: 'common.action.search' },
      ],
      modelValue: {},
    },
    global: { plugins: [i18n], components: { ElButton, ElDatePicker, ElForm, ElFormItem, ElInput, ElOption, ElSelect } },
  })
}

describe('SearchBar mobile filter collapse', () => {
  it('shows only keyword row initially and all fields after expand', async () => {
    mobileFlag.value = true
    const wrapper = mountBar()
    try {
      expect(wrapper.findAll('.search-item').length).toBe(1)
      const toggle = wrapper.find('.search-more-btn')
      expect(toggle.exists()).toBe(true)
      await toggle.trigger('click')
      expect(wrapper.findAll('.search-item').length).toBe(3)
      await toggle.trigger('click')
      expect(wrapper.findAll('.search-item').length).toBe(1)
    } finally {
      wrapper.unmount()
    }
  })

  it('shows all fields without collapse button on desktop', () => {
    mobileFlag.value = false
    const wrapper = mountBar()
    try {
      expect(wrapper.findAll('.search-item').length).toBe(3)
      expect(wrapper.find('.search-more-btn').exists()).toBe(false)
    } finally {
      wrapper.unmount()
    }
  })
})
