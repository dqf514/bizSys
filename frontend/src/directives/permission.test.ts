import { nextTick } from 'vue'
import { createPinia } from 'pinia'
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { useAuthStore } from '@/stores/auth'
import { permission } from './permission'

describe('v-permission restorable visibility', () => {
  it('keeps element mounted and restores display when permissions arrive', async () => {
    const pinia = createPinia()
    const wrapper = mount(
      {
        template: '<div><button v-permission="\'perm:edit\'">Edit</button></div>',
        directives: { permission },
      },
      { global: { plugins: [pinia] } },
    )
    try {
      const auth = useAuthStore()
      auth.perms = []
      await nextTick()
      const btn = wrapper.find('button')
      expect(btn.exists()).toBe(true)
      expect(btn.element.style.display).toBe('none')

      // 模拟权限异步拉取完成（宿主模板不引用 auth.perms，靠指令内部 watch 触发恢复）
      auth.perms = ['perm:edit']
      await nextTick()
      expect(btn.element.style.display).toBe('')

      auth.perms = []
      await nextTick()
      expect(btn.element.style.display).toBe('none')
    } finally {
      wrapper.unmount()
    }
  })
})
