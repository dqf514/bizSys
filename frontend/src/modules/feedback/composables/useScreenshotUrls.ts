/**
 * 截图缩略图 / 灯箱用的 objectURL 集合。
 *
 * 截图下载走**归属鉴权**（提交人 + 开发者），所以**不能**用 `<img src="/api/v1/feedback/attachments/1">`
 * 直连 —— 那样不带 `Authorization` 头，只会拿到 401。必须用 axios 以 blob 取回再
 * `URL.createObjectURL`（与门户二维码、OA 附件预览同一口径）。
 *
 * 生命周期：列表变化时补齐缺失项、回收已移除项；组件卸载时全部 revoke，避免 blob 泄漏。
 */

import { onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { getFeedbackScreenshotBlob } from '@/api/feedback'
import type { FeedbackAttachment } from '@/api/feedback'

export function useScreenshotUrls(items: Ref<FeedbackAttachment[]>) {
  const urls = ref<Record<number, string>>({})
  const created = new Map<number, string>()
  let seq = 0

  async function ensure(list: FeedbackAttachment[]) {
    const ticket = ++seq
    const wanted = new Set(list.map((i) => i.id))
    // 回收已从列表移除的 objectURL
    for (const [id, url] of created) {
      if (!wanted.has(id)) {
        URL.revokeObjectURL(url)
        created.delete(id)
      }
    }
    await Promise.all(
      list
        .filter((i) => !created.has(i.id))
        .map(async (i) => {
          try {
            const blob = await getFeedbackScreenshotBlob(i.id)
            const url = URL.createObjectURL(blob)
            created.set(i.id, url)
          } catch {
            /* http 层已提示；该张留空占位 */
          }
        }),
    )
    if (ticket !== seq) return
    urls.value = Object.fromEntries(list.map((i) => [i.id, created.get(i.id) ?? '']))
  }

  watch(items, (list) => void ensure(list ?? []), { immediate: true, deep: true })

  onBeforeUnmount(() => {
    for (const url of created.values()) URL.revokeObjectURL(url)
    created.clear()
  })

  return urls
}
