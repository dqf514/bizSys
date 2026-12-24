import { onMounted, onUnmounted, ref } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import i18n from '@/i18n'

/** 键序无关的稳定序列化：对象键递归排序，避免 reactive 重建顺序差异造成假 dirty */
export function stableStringify(value: unknown): string {
  const normalized = JSON.stringify(value, (_key, v: unknown) => {
    if (v !== null && typeof v === 'object' && !Array.isArray(v)) {
      const src = v as Record<string, unknown>
      const out: Record<string, unknown> = {}
      for (const k of Object.keys(src).sort()) out[k] = src[k]
      return out
    }
    return v
  })
  return normalized ?? ''
}

/** 弹确认框询问是否放弃未保存修改；确认返回 true，取消或叉掉均返回 false */
export async function confirmDiscard(message?: string): Promise<boolean> {
  const t = i18n.global.t
  try {
    await ElMessageBox.confirm(
      message ?? t('common.guard.message'),
      t('common.guard.title'),
      {
        type: 'warning',
        distinguishCancelAndClose: true,
        confirmButtonText: t('common.guard.discard'),
        cancelButtonText: t('common.guard.stay'),
      },
    )
    return true
  } catch {
    return false
  }
}

/**
 * 未保存离开守卫：
 * - SPA 内路由离开（侧栏切页、返回按钮、页签关闭等触发路由跳转）弹确认；
 * - 浏览器刷新 / 关闭标签页走原生 beforeunload 确认；
 * - 表单初次加载完与保存成功后调用 `markClean()` 更新基线，避免误报与保存后跳转被拦。
 */
export function useDirtyGuard(snapshot: () => unknown, options?: { message?: string }) {
  let baseline = stableStringify(snapshot())
  const bypassOnce = ref(false)

  function isDirty(): boolean {
    return stableStringify(snapshot()) !== baseline
  }

  function markClean() {
    baseline = stableStringify(snapshot())
  }

  function allowLeaveOnce() {
    bypassOnce.value = true
  }

  onBeforeRouteLeave(async () => {
    if (bypassOnce.value) {
      bypassOnce.value = false
      return true
    }
    if (!isDirty()) return true
    return confirmDiscard(options?.message)
  })

  function onBeforeUnload(e: BeforeUnloadEvent) {
    if (!isDirty()) return
    e.preventDefault()
    e.returnValue = ''
  }

  onMounted(() => window.addEventListener('beforeunload', onBeforeUnload))
  onUnmounted(() => window.removeEventListener('beforeunload', onBeforeUnload))

  return { isDirty, markClean, allowLeaveOnce }
}
