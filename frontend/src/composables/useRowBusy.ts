import { ref } from 'vue'

/**
 * 行内异步动作的防重入守卫。
 *
 * 列表行内的「提交审批 / 批准 / 驳回 / 恢复」等动作普遍没有 loading：
 * 用户双击会在 `await ElMessageBox.confirm` 或网络往返期间发出两次请求，
 * **产生两条重复的审批实例**（后端 `engine.start()` 拦不住同一条业务单据的并发提交）。
 *
 * 用法：
 * ```ts
 * const busy = useRowBusy()
 * function rowActions(row: X) {
 *   return [{ key: 'submit', tip: '...', loading: busy.isBusy(row.id) }]
 * }
 * async function doSubmit(row: X) {
 *   await busy.run(row.id, async () => { await submitX(row.id) })
 * }
 * ```
 * `key` 可以是行 id，也可以是任意能唯一定位「哪个动作 + 哪一行」的字符串。
 */
export function useRowBusy() {
  const busy = ref<Record<string, boolean>>({})

  function isBusy(key: string | number | null | undefined): boolean {
    if (key === null || key === undefined) return false
    return busy.value[String(key)] === true
  }

  /** 已加锁则直接 resolve（不重复发请求）；否则加锁执行，结束后解锁 */
  async function run(key: string | number, fn: () => Promise<unknown>): Promise<void> {
    const k = String(key)
    if (busy.value[k]) return
    busy.value[k] = true
    try {
      await fn()
    } finally {
      delete busy.value[k]
    }
  }

  return { busy, isBusy, run }
}
