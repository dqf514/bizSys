/**
 * 危险删除（0.53.0）—— 统一「先评估、再警告、后进回收站」的口径。
 *
 * 三步，缺一不可：
 * 1. **预演**：`DELETE …?dry_run=1` 只评估关联影响、一个字节都不写；
 * 2. **警告**：把「谁还在引用它」列出来，必须勾选确认才能继续；
 * 3. **真删**：仍然走回收站（保留期 30 / 90 / 180 天内可恢复，超期自动清除）。
 *
 * 入口一律放在**详情 / 查看页面**，不在列表行操作里（列表只保留查看 / 编辑等无损动作）。
 */
import { reactive } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { withDryRun } from '@/api/http'

export interface ImpactItem {
  table: string
  column: string
  label: string
  count: number
}

export interface DangerDeleteRequest {
  /** 真删（**只传接口调用**，不要再包一层二次确认） */
  remove: () => Promise<unknown>
  /**
   * 预演。**不传则默认用 `dry_run` 重放 `remove`** —— 后端只评估影响、不删，
   * 所以不需要为每个域另写「预演版」客户端。
   */
  preview?: () => Promise<ImpactItem[] | { impact?: ImpactItem[] }>
  /** 弹窗标题（一般是被删对象的名称） */
  title?: string
  /** 删除成功后的回调（刷新列表 / 关弹窗） */
  onDone?: () => void
}

/**
 * **全局单例**：确认弹窗只在 `AppShell` 挂一次，任何地方（详情页 / 列表兜底）都能触发。
 * 组件里用 `useDangerDelete()` 拿到的就是这份状态。
 */
const state = reactive({
  visible: false,
  loading: false,
  deleting: false,
  previewError: false,
  title: '',
  items: [] as ImpactItem[],
  pending: null as DangerDeleteRequest | null,
})

/** 被删对象的展示名：按常见字段名挑一个能认出来的 */
export function pickTitle(row: unknown): string {
  const obj = (row ?? {}) as Record<string, unknown>
  for (const key of [
    'name',
    'title',
    'instrumentName',
    'instrumentNo',
    'planNo',
    'certNo',
    'checkNo',
    'taskNo',
    'orderNo',
    'projectNo',
    'contractNo',
    'visitNo',
    'code',
    'no',
  ]) {
    const value = obj[key]
    if (typeof value === 'string' && value.trim()) return value.trim()
  }
  return String(obj.id ?? '')
}

let requestSeq = 0

export function useDangerDelete() {
  const { t } = useI18n()

  /** 打开确认弹窗（先跑预演） */
  async function request(req: DangerDeleteRequest) {
    const seq = ++requestSeq
    state.pending = req
    state.title = req.title ?? ''
    state.items = []
    state.previewError = false
    state.visible = true
    state.loading = true
    try {
      const res = req.preview ? await req.preview() : await withDryRun(req.remove)
      if (seq !== requestSeq) return
      state.items = Array.isArray(res) ? res : ((res as { impact?: ImpactItem[] })?.impact ?? [])
    } catch {
      if (seq !== requestSeq) return
      // fail-closed：预演失败绝不当作「无影响」，必须禁止确认删除
      state.items = []
      state.previewError = true
    } finally {
      if (seq === requestSeq) state.loading = false
    }
  }

  function cancel() {
    requestSeq += 1
    state.previewError = false
    state.visible = false
    state.pending = null
  }

  /** 用户已确认 → 真删 */
  async function confirm() {
    const req = state.pending
    if (!req || state.deleting) return
    state.deleting = true
    try {
      await req.remove()
      ElMessage.success(t('common.message.deleteSuccess'))
      state.visible = false
      state.pending = null
      req.onDone?.()
    } catch {
      /* http 已提示（被引用 / 状态不允许等由服务端拦） */
    } finally {
      state.deleting = false
    }
  }

  return { state, request, cancel, confirm }
}
