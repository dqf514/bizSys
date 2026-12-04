/* eslint-disable vue/one-component-per-file -- 测试内使用多个轻量组件桩 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, nextTick, ref } from 'vue'
import type { OaField } from '@/api/types'
import FormRenderer from './FormRenderer.vue'

vi.mock('@vueuse/core', async () => {
  const { ref } = await import('vue')
  return { useMediaQuery: () => ref(false) }
})

vi.mock('vue-i18n', () => ({ useI18n: () => ({ t: (key: string) => key }) }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ user: null }) }))
vi.mock('@/modules/oa/formLogic', () => ({
  evalConditionGroup: () => true,
  evalFormula: () => 0,
  isEmptyValue: (value: unknown) => value == null || value === '',
  isFieldReadonly: () => false,
  isFieldRequired: (field: OaField) => Boolean(field.required),
  isFieldVisible: () => true,
  isFormulaBroken: () => false,
}))

vi.mock('./OaControl.vue', async () => {
  const { defineComponent } = await import('vue')
  return {
    default: defineComponent({
      props: { disabled: { type: Boolean, default: false } },
      emits: ['update:modelValue'],
      template: '<button type="button" class="control-stub" :data-disabled="String(disabled)" @click="$emit(\'update:modelValue\', \'changed\')">control</button>',
    }),
  }
})

vi.mock('./DetailField.vue', async () => {
  const { defineComponent } = await import('vue')
  return { default: defineComponent({ template: '<div />' }) }
})

vi.mock('./LeaveCalendarField.vue', async () => {
  const { defineComponent } = await import('vue')
  return { default: defineComponent({ template: '<div />' }) }
})

const apps: ReturnType<typeof createApp>[] = []

function mountRenderer(design: boolean) {
  const selected = ref('')
  const parentClicks = ref(0)
  const modelValue = ref<Record<string, unknown>>({})
  const fields: OaField[] = [
    { id: 'field-a', key: 'field_a', label: 'A', type: 'text', required: false },
    { id: 'field-b', key: 'field_b', label: 'B', type: 'text', required: false },
  ]
  const Host = defineComponent({
    components: { FormRenderer },
    setup: () => ({ selected, parentClicks, modelValue, fields, design }),
    template: `
      <section class="host" @click="parentClicks += 1">
        <FormRenderer v-model="modelValue" :fields="fields" :design="design" :selected-key="selected" @select="selected = $event" />
      </section>
      <output class="selected">{{ selected }}</output>
      <output class="parent-clicks">{{ parentClicks }}</output>
      <output class="model">{{ JSON.stringify(modelValue) }}</output>
    `,
  })
  const app = createApp(Host)
  app.component('ElForm', defineComponent({ template: '<form><slot /></form>' }))
  app.component('ElFormItem', defineComponent({ template: '<div><slot /><slot name="label" /></div>' }))
  app.component('ElDivider', defineComponent({ template: '<div><slot /></div>' }))
  app.component('ElIcon', defineComponent({ template: '<span><slot /></span>' }))
  app.component('ElButton', defineComponent({ template: '<button><slot /></button>' }))
  apps.push(app)
  const root = document.createElement('div')
  document.body.appendChild(root)
  app.mount(root)
  return root
}

afterEach(() => {
  apps.splice(0).forEach((app) => app.unmount())
  document.body.innerHTML = ''
})

describe('FormRenderer design interactions', () => {
  it('selects existing fields without bubbling into the section', async () => {
    const root = mountRenderer(true)
    await nextTick()
    const items = root.querySelectorAll<HTMLElement>('.fr-item')
    items[0]!.click()
    await nextTick()
    expect(root.querySelector('.selected')?.textContent).toBe('field_a')
    expect(root.querySelector('.parent-clicks')?.textContent).toBe('0')
    expect(items[0]!.classList.contains('fr-active')).toBe(true)

    items[1]!.click()
    await nextTick()
    expect(root.querySelector('.selected')?.textContent).toBe('field_b')
    expect(root.querySelector('.parent-clicks')?.textContent).toBe('0')
  })

  it('disables controls and ignores design-time value updates', async () => {
    const root = mountRenderer(true)
    await nextTick()
    const control = root.querySelector<HTMLButtonElement>('.control-stub')!
    expect(control.dataset.disabled).toBe('true')
    control.click()
    await nextTick()
    expect(root.querySelector('.model')?.textContent).toBe('{}')
  })

  it('keeps normal form editing enabled outside the designer', async () => {
    const root = mountRenderer(false)
    await nextTick()
    const control = root.querySelector<HTMLButtonElement>('.control-stub')!
    expect(control.dataset.disabled).toBe('false')
    control.click()
    await nextTick()
    expect(root.querySelector('.model')?.textContent).toBe('{"field_a":"changed"}')
  })
})
