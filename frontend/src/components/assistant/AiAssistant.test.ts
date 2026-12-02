/* eslint-disable vue/one-component-per-file -- 测试内使用轻量组件桩 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, nextTick, ref } from 'vue'
import AiAssistant from './AiAssistant.vue'

const assistantEnabled = ref(true)

vi.mock('@/composables/useAiCapabilities', () => ({
  useAiCapabilities: () => ({
    ensureLoaded: vi.fn(),
    featureOn: (feature: string) => feature === 'assistant' && assistantEnabled.value,
  }),
}))
vi.mock('@/composables/useIsMobile', () => ({ useIsMobile: () => ({ isMobile: ref(true) }) }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ menus: [] }) }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock('vue-i18n', async (importOriginal) => ({
  ...(await importOriginal<typeof import('vue-i18n')>()),
  useI18n: () => ({ t: (key: string) => key }),
}))

const apps: ReturnType<typeof createApp>[] = []

function mountAssistant() {
  const app = createApp(AiAssistant)
  app.component('ElIcon', defineComponent({ template: '<span><slot /></span>' }))
  app.component('ElButton', defineComponent({ template: '<button type="button"><slot /></button>' }))
  app.component('ElInput', defineComponent({ template: '<input />' }))
  app.component('ElTag', defineComponent({ template: '<span><slot /></span>' }))
  apps.push(app)
  const root = document.createElement('div')
  document.body.appendChild(root)
  app.mount(root)
  return root
}

afterEach(() => {
  apps.splice(0).forEach((app) => app.unmount())
  document.body.innerHTML = ''
  assistantEnabled.value = true
})

describe('AiAssistant visibility setting', () => {
  it('shows and hides both the floating entry and open panel with the assistant setting', async () => {
    const root = mountAssistant()
    await nextTick()
    const entry = root.querySelector<HTMLButtonElement>('.ai-assistant-entry')
    expect(entry).not.toBeNull()
    entry!.click()
    await nextTick()
    expect(document.querySelector('.ai-assistant-panel')).not.toBeNull()

    assistantEnabled.value = false
    await nextTick()
    expect(root.querySelector('.ai-assistant-entry')).toBeNull()
    expect(document.querySelector('.ai-assistant-panel')).toBeNull()

    assistantEnabled.value = true
    await nextTick()
    expect(root.querySelector('.ai-assistant-entry')).not.toBeNull()
  })
})
