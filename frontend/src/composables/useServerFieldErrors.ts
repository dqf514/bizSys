import { reactive } from 'vue'
import { ApiError } from '@/api/http'

/**
 * 把服务端的**字段级**校验错误挂到 `el-form-item` 的 `:error` 上。
 *
 * 背景（P2-8）：后端 `core/exceptions.py` 把 `exc.errors()[:5]` 用 `"; "` 拍平成一个字符串
 * 且 `data=None` —— 字段数组在服务端即被销毁，第 6 个起的错误静默丢弃。用户只看到一条
 * `formId: Input should be a valid integer; data: Field required`，不知道该改哪个框。
 *
 * `http.ts` 的失败拦截器已经把这串文案反解成 `ApiError.fieldErrors`
 * （见 `parseValidationMessage`），这里只负责把它接到表单上：
 *
 * ```vue
 * <script setup>
 * const { fieldErrors, applyServerErrors, clearServerErrors } = useServerFieldErrors()
 * async function save() {
 *   try { await api.save(form) }
 *   catch (e) { if (!applyServerErrors(e)) ElMessage.error(...) }
 * }
 * </script>
 * <template>
 *   <el-form-item :error="fieldErrors.name" prop="name">…</el-form-item>
 * </template>
 * ```
 *
 * 局限（需后端配合）：后端应改成返回结构化 `data.errors[]`（`{field, message, type}`），
 * 前端才能拿到完整字段清单与多错误；现在只能从 message 反解，且最多 5 条。
 */
export function useServerFieldErrors() {
  const fieldErrors = reactive<Record<string, string>>({})

  /**
   * 把 `ApiError.fieldErrors` 写进 `fieldErrors`。
   *
   * @returns 是否解析出了字段级错误（false = 交给调用方按普通错误处理）
   */
  function applyServerErrors(e: unknown): boolean {
    clearServerErrors()
    if (!(e instanceof ApiError)) return false
    const entries = Object.entries(e.fieldErrors)
    if (!entries.length) return false
    for (const [field, message] of entries) fieldErrors[field] = message
    return true
  }

  function clearServerErrors() {
    for (const k of Object.keys(fieldErrors)) delete fieldErrors[k]
  }

  return { fieldErrors, applyServerErrors, clearServerErrors }
}
