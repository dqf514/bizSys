import type { Directive, DirectiveBinding } from 'vue'
import { watch, type WatchStopHandle } from 'vue'
import { useAuthStore } from '@/stores/auth'

/**
 * 权限指令：值可以是单个权限码，也可以是权限码数组（任一满足即显示）。
 * 不用 removeChild 摘 DOM（破坏 Vue 虚拟 DOM 锚点且权限后加载时无法恢复），
 * 改为 display 显隐并 watch Pinia 权限/角色集：异步拉取权限或角色调整后无需宿主重渲染也能生效。
 */
type BindingValue = string | string[] | undefined
const values = new WeakMap<HTMLElement, BindingValue>()
const stops = new WeakMap<HTMLElement, WatchStopHandle>()

function sync(el: HTMLElement) {
  const value = values.get(el)
  if (!value) {
    el.style.display = ''
    return
  }
  const codes = Array.isArray(value) ? value.filter(Boolean) : [value]
  if (!codes.length) {
    el.style.display = ''
    return
  }
  const auth = useAuthStore()
  el.style.display = codes.some((code) => auth.hasPerm(code)) ? '' : 'none'
}

export const permission: Directive<HTMLElement, string | string[]> = {
  mounted(el: HTMLElement, binding: DirectiveBinding<string | string[]>) {
    values.set(el, binding.value)
    sync(el)
    const auth = useAuthStore()
    stops.set(
      el,
      watch(
        () => [auth.perms.slice(), (auth.user?.roles ?? []).slice()],
        () => sync(el),
        { deep: true },
      ),
    )
  },
  updated(el, binding) {
    values.set(el, binding.value)
    sync(el)
  },
  unmounted(el) {
    stops.get(el)?.()
    stops.delete(el)
    values.delete(el)
  },
}

export default permission
