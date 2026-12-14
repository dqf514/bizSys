/**
 * 对外免登录页面的 http 实例（访客自助预约 `/v/*`、通行凭证页）。
 *
 * 刻意**不复用** `http.ts` / `portalHttp.ts`：
 *
 * - 不带任何 token —— 公开页可能被员工在同一个浏览器里打开，带上内部 token 反而会
 *   在 401 时触发 refresh / 跳登录页，把访客正在填的表单冲掉；
 * - 401 / 403 **不跳转**，只提示 —— 公开页没有「去登录」这个选项；
 * - 只做信封拆解与错误提示。
 */

import axios, { type AxiosInstance, type AxiosRequestConfig, type AxiosResponse } from 'axios'
import { ElMessage } from 'element-plus'
import i18n from '@/i18n'

export const publicHttp: AxiosInstance = axios.create({
  baseURL: '/api/v1',
  timeout: 30000,
})

function notify(message: string) {
  ElMessage.error(message || i18n.global.t('common.message.operationFailed'))
}

publicHttp.interceptors.response.use(
  (response: AxiosResponse) => {
    if (response.config.responseType === 'blob') return response
    const data = response.data as { code?: number; message?: string }
    if (data && typeof data === 'object' && 'code' in data) {
      if (data.code === 0) return response
      const msg = data.message || i18n.global.t('common.message.operationFailed')
      notify(msg)
      return Promise.reject(new Error(msg))
    }
    return response
  },
  (error) => {
    const payload = error?.response?.data as { message?: string } | undefined
    notify(payload?.message || i18n.global.t('common.message.networkError'))
    return Promise.reject(error)
  },
)

/** 已拆信封的 JSON 请求 */
export async function publicRequest<T>(config: AxiosRequestConfig): Promise<T> {
  const resp = await publicHttp.request<{ code: number; data: T }>(config)
  return (resp.data as { data: T }).data
}

/**
 * 取二进制内容（如通行二维码 SVG）。
 *
 * 业务异常时后端仍回 **HTTP 200 + JSON 信封**（`BizException` 默认不改状态码），
 * 所以这里必须自己识别「blob 里装的是 JSON」并把文案抛出去 —— 否则页面会拿到一个
 * 永远裂开的 `<img>`。
 */
export async function publicBlob(path: string, params?: Record<string, string>): Promise<Blob> {
  const resp = await publicHttp.request<Blob>({
    url: path,
    method: 'get',
    params,
    responseType: 'blob',
  })
  const blob = resp.data as Blob
  if (blob.type && blob.type.includes('json')) {
    const text = await blob.text()
    let message = i18n.global.t('common.message.operationFailed')
    try {
      const payload = JSON.parse(text) as { code?: number; message?: string }
      if (payload.code === 0) return blob
      message = payload.message || message
    } catch {
      /* 非 JSON 就按失败处理 */
    }
    notify(message)
    throw new Error(message)
  }
  return blob
}
