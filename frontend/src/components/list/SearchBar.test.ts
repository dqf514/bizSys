import { createI18n } from 'vue-i18n'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h } from 'vue'
import { beforeAll, describe, expect, it, vi } from 'vitest'
import commonZh from '@/locales/zh-CN/common.json'
import { ElButton, ElDatePicker, ElForm, ElFormItem, ElInput, ElOption, ElSelect } from 'element-plus'
import { useAuthStore } from '@/stores/auth'

const mobileFlag = vi.hoisted(() => ({ value: true }))

vi.mock('@/composables/useIsMobile', () => ({
  useIsMobile: () => ({ isMobile: mobileFlag }),
}))

vi.mock('vue-router', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  useRoute: () => ({ path: '/crm/customers' }),
}))

vi.mock('@/api/auth', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  updatePrefs: vi.fn().mockResolvedValue({ code: 0 }),
}))

import SearchBar from './SearchBar.vue'

const PopoverStub = defineComponent({
  name: 'ElPopover',
  setup(_, { slots }) {
    return () => h('div', { class: 'popover-stub' }, [slots.reference?.(), slots.default?.()])
  },
})

beforeAll(() => {
  setActivePinia(createPinia())
  if (!globalThis.ResizeObserver) {
    globalThis.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver
  }
})

function mountBar(modelValue: Record<string, unknown> = {}) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const auth = useAuthStore()
  auth.user = { ...(auth.user ?? {}), prefs: {} } as NonNullable<typeof auth.user>
  const i18n = createI18n({ legacy: false, locale: 'zh-CN', messages: { 'zh-CN': { common: commonZh } } })
  return mount(SearchBar, {
    props: {
      fields: [
        { key: 'q', labelKey: 'common.action.search' },
        { key: 'status', labelKey: 'common.action.search', type: 'select' },
        { key: 'code', labelKey: 'common.action.search' },
      ],
      modelValue,
    },
    global: {
      plugins: [i18n, pinia],
      components: {
        ElButton,
        ElDatePicker,
        ElForm,
        ElFormItem,
        ElInput,
        ElOption,
        ElSelect,
        ElPopover: PopoverStub,
      },
      stubs: { ElIcon: true },
    },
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

describe('SearchBar saved filter presets', () => {
  it('saves current filter values and re-applies them via update:modelValue + search', async () => {
    mobileFlag.value = false
    const wrapper = mountBar({ q: 'bearing', status: 'draft', external: 'untouched' })
    try {
      const inputs = wrapper.findAll('.preset-save-row input')
      await inputs[0]!.setValue('My view')
      await wrapper.find('.preset-save-row button').trigger('click')
      await wrapper.vm.$nextTick()

      const applyBtn = wrapper.find('.preset-apply')
      expect(applyBtn.exists()).toBe(true)
      expect(applyBtn.text()).toBe('My view')

      await wrapper.setProps({ modelValue: { q: 'other kw', status: 'approved', external: 'untouched' } })
      await applyBtn.trigger('click')

      const updates = wrapper.emitted('update:modelValue') ?? []
      expect(updates.length).toBeGreaterThan(0)
      const last = updates[updates.length - 1]![0] as Record<string, unknown>
      expect(last.q).toBe('bearing')
      expect(last.status).toBe('draft')
      expect(last.external).toBe('untouched')
      expect(wrapper.emitted('search')).toHaveLength(1)
    } finally {
      wrapper.unmount()
    }
  })
})
