import axios, { AxiosError, type AxiosInstance, type AxiosRequestConfig, type AxiosResponse } from 'axios'
import { ElMessage } from 'element-plus'
import i18n from '@/i18n'
import { ERR } from './types'

const ACCESS_KEY = 'bs.access_token'
const REFRESH_KEY = 'bs.refresh_token'

/**
 * 登录状态存储分两档（登录页「记住登录状态」）：
 * - 记住（remember=true）→ localStorage：跨浏览器重启保留，refresh token 30 天
 * - 不记住（remember=false）→ sessionStorage：仅本次浏览器会话，关掉浏览器即失效
 *
 * 两档**互斥**：写入一档时清掉另一档，避免两套令牌并存导致口径错乱。
 */
function activeStore(): Storage {
  // sessionStorage 有令牌 = 当前是「本次会话」登录；否则用 localStorage（含旧版本遗留会话）
  return sessionStorage.getItem(ACCESS_KEY) ? sessionStorage : localStorage
}

export function getAccessToken() {
  return activeStore().getItem(ACCESS_KEY) || ''
}
export function getRefreshToken() {
  return activeStore().getItem(REFRESH_KEY) || ''
}
/** 当前会话是否为「记住登录状态」的长期会话（令牌落在 localStorage） */
export function isRemembered(): boolean {
  return activeStore() === localStorage && !!localStorage.getItem(ACCESS_KEY)
}
export function setTokens(access: string, refresh?: string, remember = true) {
  const local = remember ? localStorage : sessionStorage
  const other = remember ? sessionStorage : localStorage
  other.removeItem(ACCESS_KEY)
  other.removeItem(REFRESH_KEY)
  local.setItem(ACCESS_KEY, access)
  if (refresh) local.setItem(REFRESH_KEY, refresh)
}
export function clearTokens() {
  for (const s of [localStorage, sessionStorage]) {
    s.removeItem(ACCESS_KEY)
    s.removeItem(REFRESH_KEY)
  }
}

function notify(message: string) {
  ElMessage.error(message || i18n.global.t('common.message.operationFailed'))
}

export function toQuery(params: Record<string, unknown>): Record<string, string> {
  const out: Record<string, string> = {}
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '') continue
    if (k === 'filters' && typeof v === 'object') {
      for (const [fk, fv] of Object.entries(v as Record<string, unknown>)) {
        if (fv === undefined || fv === null || fv === '') continue
        out[`filters[${fk}]`] = String(fv)
      }
      continue
    }
    if (k === 'range' && typeof v === 'object') {
      for (const [rk, rv] of Object.entries(v as Record<string, unknown>)) {
        if (rv === undefined || rv === null || rv === '') continue
        out[`range[${rk}]`] = String(rv)
      }
      continue
    }
    out[k] = String(v)
  }
  return out
}

/* ---------------- 结构化错误 ---------------- */

/**
 * 业务 / HTTP 错误的统一形状。`request()` 与 `download()` 的**所有** reject 都是它。
 *
 * 以前成功拦截器 reject `new Error(msg)`、失败拦截器 reject 原始 `AxiosError` —— 调用方
 * 只能拿到 `message`，拿不到错误码（无法区分 70005 流程已启用 / 70006 流程已停用），
 * 422 的字段级错误更是完全丢失。
 */
export class ApiError extends Error {
  /** 后端信封里的 `code`（0 = 成功，不会出现在这里） */
  readonly code: number | undefined
  /** HTTP 状态码；信封正常返回（200 + 非 0 code）时为 undefined */
  readonly status: number | undefined
  /** 422 校验错误解析出的「字段名 → 文案」；非 422 为空对象 */
  readonly fieldErrors: Record<string, string>
  readonly cause: unknown

  constructor(
    message: string,
    opts: { code?: number; status?: number; fieldErrors?: Record<string, string>; cause?: unknown } = {},
  ) {
    super(message)
    this.name = 'ApiError'
    this.code = opts.code
    this.status = opts.status
    this.fieldErrors = opts.fieldErrors ?? {}
    this.cause = opts.cause
  }
}

/** snake_case → camelCase（后端 `loc` 可能是字段名，也可能是 camelCase 别名） */
function toCamel(name: string): string {
  return name.replace(/_([a-z0-9])/g, (_, c: string) => c.toUpperCase())
}

/**
 * 从 422 的**结构化** `data.errors[]` 还原「字段 → 错误」。
 *
 * 后端 `core/exceptions.py` 现在下发 `data.errors = [{field, message, type}]`（全量、
 * 不截断），这里直接用它；只有当 `data.errors` 缺失（老版本后端或网关剥掉了 data）时，
 * 才回落到从扁平 message 反解的 `parseValidationMessage`。
 */
export function parseValidationErrors(data: unknown): Record<string, string> {
  const out: Record<string, string> = {}
  const errors = (data as { errors?: unknown } | null | undefined)?.errors
  if (!Array.isArray(errors)) return out
  for (const item of errors) {
    if (!item || typeof item !== 'object') continue
    const rawField = String((item as { field?: unknown }).field ?? '').trim()
    const reason = String((item as { message?: unknown }).message ?? '').trim()
    if (!rawField || !reason) continue
    // 同一个字段可能报多条，只保留第一条（el-form-item 的 error 只能显示一条）
    if (!(rawField in out)) out[rawField] = reason
    const camel = toCamel(rawField)
    if (camel !== rawField && !(camel in out)) out[camel] = reason
  }
  return out
}

/**
 * 从 422 的扁平文案里还原「字段 → 错误」（**回落路径**，仅当后端没给 `data.errors`）。
 *
 * 局限：① 第 6 个起的错误在服务端被静默丢弃；② 单条 msg 内部若含 `"; "` 会被误切；
 * ③ 嵌套字段的 `loc` 被 `.` 连接（`a.b`），这里按整串当字段名。
 */
export function parseValidationMessage(message: string): Record<string, string> {
  const out: Record<string, string> = {}
  if (!message) return out
  for (const part of message.split('; ')) {
    const idx = part.indexOf(': ')
    if (idx <= 0) continue
    const rawField = part.slice(0, idx).trim()
    const reason = part.slice(idx + 2).trim()
    if (!rawField || !reason) continue
    // 同一个字段可能报多条，只保留第一条（el-form-item 的 error 只能显示一条）
    if (!(rawField in out)) out[rawField] = reason
    const camel = toCamel(rawField)
    if (camel !== rawField && !(camel in out)) out[camel] = reason
  }
  return out
}

/**
 * 解析 `content-disposition` 里的文件名。**没有该头时返回空串** ——
 * 旧实现此时返回 `'export.xlsx'`，导致 `download()` 的 `fallbackName` 形同死参数
 * （`parsed.fileName || fallbackName` 永远取前者），调用方传的 `'dicts.xlsx'` /
 * `'depts.xlsx'` / `'customer-template.xlsx'` 全部无效。
 */
export function parseContentDisposition(disposition: string): string {
  if (!disposition) return ''
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition)
  if (!match?.[1]) return ''
  try {
    return decodeURIComponent(match[1])
  } catch {
    return match[1]
  }
}

let refreshPromise: Promise<string | null> | null = null

async function refreshAccessToken(): Promise<string | null> {
  const refreshToken = getRefreshToken()
  if (!refreshToken) return null
  // 刷新会轮换 refresh token（后端吊销旧的），**必须把新的存回去**，
  // 否则 15 分钟后下一次刷新会拿已失效的旧 token → 被踢回登录页
  const remember = isRemembered()
  if (!refreshPromise) {
    refreshPromise = (async () => {
      try {
        const resp = await axios.post('/api/v1/auth/refresh', { refresh_token: refreshToken })
        const payload = resp.data
        if (payload?.code === 0 && payload.data?.access_token) {
          setTokens(payload.data.access_token, payload.data.refresh_token, remember)
          return payload.data.access_token as string
        }
        return null
      } catch {
        return null
      } finally {
        refreshPromise = null
      }
    })()
  }
  return refreshPromise
}

interface RetriableConfig extends AxiosRequestConfig {
  _retried?: boolean
  silent?: boolean
}

export interface RequestOptions extends AxiosRequestConfig {
  /**
   * 为 true 时**不弹全局错误 toast**，由调用方自己处理错误。
   *
   * 用于「通用文案会误导用户」的场景：例如查看证件号明文被运行时 SoD 拒绝（403）时，
   * 默认会弹「无权限」—— 读起来像权限没配好，实际是「不能查看自己刚改过的档案」。
   */
  silent?: boolean
}

export const http: AxiosInstance = axios.create({
  baseURL: '/api/v1',
  timeout: 60000,
})

/**
 * 删除预演开关（0.53.0）：置位期间发出的 **DELETE** 请求自动带 `?dry_run=1` ——
 * 后端只评估关联影响、不删任何东西（见 `app/common/impact.py`）。
 *
 * 这样预演就能**复用页面自己的删除函数**，不必为每个域再写一个「预演版」客户端。
 */
let dryRunFlag = false
let dryRunChain: Promise<unknown> = Promise.resolve()

/**
 * 删除预演串行化：并发调用两个 withDryRun 时排队执行，避免 A 结束复位全局布尔后 B 的 DELETE 变成真删。
 * 单个预演内部请求串行/并发都共享同一段标志窗口（外层 fn() Promise 结束时才复位）。
 */
export function withDryRun<T>(fn: () => Promise<T>): Promise<T> {
  const task = dryRunChain.then(async () => {
    dryRunFlag = true
    try {
      return await fn()
    } finally {
      dryRunFlag = false
    }
  })
  dryRunChain = task.then(
    () => undefined,
    () => undefined,
  )
  return task
}

http.interceptors.request.use((config) => {
  const token = getAccessToken()
  if (token) {
    config.headers = config.headers ?? {}
    ;(config.headers as Record<string, string>).Authorization = `Bearer ${token}`
  }
  if (dryRunFlag && String(config.method ?? "").toLowerCase() === "delete") {
    config.params = { ...(config.params ?? {}), dry_run: 1 }
  }
  return config
})

type BlobOk = { ok: true; blob: Blob; fileName: string }
type BlobFail = { ok: false; message: string; code?: number }

/**
 * blob 响应只在拦截器里解析**一次**，结果按 response 对象缓存，`download()` 直接复用。
 * 旧实现拦截器解析一遍、`download()` 再 `blob.text()` 读一遍 —— 大文件（导出全量台账）
 * 会被读两遍，且 `download()` 里的 notify 分支因为拦截器已 reject 而不可达。
 */
const parsedBlobs = new WeakMap<AxiosResponse, BlobOk | BlobFail>()

function extractEnvelopeMessage(data: unknown): string {
  if (data && typeof data === 'object' && 'message' in data) {
    return String((data as { message: unknown }).message ?? '')
  }
  return ''
}

async function parseBlobResponse(resp: AxiosResponse): Promise<BlobOk | BlobFail> {
  const blob = resp.data as Blob
  const disposition = (resp.headers?.['content-disposition'] as string) || ''
  const fileName = parseContentDisposition(disposition)
  // error envelope delivered as blob/json
  if (blob.type && blob.type.includes('json')) {
    try {
      const text = await blob.text()
      const json = JSON.parse(text) as { code?: number; message?: string }
      if (json.code !== undefined && json.code !== 0) {
        return {
          ok: false,
          code: json.code,
          message: json.message || i18n.global.t('common.message.operationFailed'),
        }
      }
    } catch {
      /* keep as file */
    }
  }
  return { ok: true, blob, fileName }
}

async function handleAuthFailure(original: RetriableConfig): Promise<AxiosResponse> {
  const fresh = await refreshAccessToken()
  if (!fresh) {
    clearTokens()
    if (!location.pathname.startsWith('/login')) {
      location.href = '/login'
    }
    throw new axios.CanceledError('session expired')
  }
  original._retried = true
  ;(original.headers as Record<string, string>).Authorization = `Bearer ${fresh}`
  return http.request(original)
}

http.interceptors.response.use(
  async (response: AxiosResponse) => {
    const config = response.config as RetriableConfig
    if (response.config.responseType === 'blob') {
      const parsed = await parseBlobResponse(response)
      parsedBlobs.set(response, parsed)
      if (!parsed.ok) {
        if (!config.silent) notify(parsed.message)
        return Promise.reject(new ApiError(parsed.message, { code: parsed.code }))
      }
      return response
    }
    const data = response.data as { code?: number; message?: string }
    if (data && typeof data === 'object' && 'code' in data) {
      if (data.code === 0) return response
      if (data.code === ERR.AUTH_UNAUTHORIZED && !config._retried) {
        return handleAuthFailure(config)
      }
      const msg = data.message || i18n.global.t('common.message.operationFailed')
      if (!config.silent) notify(msg)
      return Promise.reject(new ApiError(msg, { code: data.code }))
    }
    return response
  },
  async (error: AxiosError) => {
    const config = error.config as RetriableConfig | undefined
    const status = error.response?.status
    if (status === 401 && config && !config._retried && !config.url?.includes('/auth/login')) {
      try {
        return await handleAuthFailure(config)
      } catch (e) {
        return Promise.reject(e)
      }
    }
    if (error.response?.config?.responseType === 'blob') {
      const blobMsg = i18n.global.t('common.message.operationFailed')
      if (!config?.silent) notify(blobMsg)
      return Promise.reject(new ApiError(blobMsg, { status, cause: error }))
    }
    const payload = error.response?.data as { message?: string; code?: number; data?: unknown } | undefined
    let msg: string
    if (status === 404) {
      msg = payload?.message || i18n.global.t('common.message.loadFailed')
    } else if (status === 403) {
      // 20007 step-up 需要把后端文案透出（引导二次验证），其余 403 统一友好文案、权限码不外抛
      if (payload?.code === ERR.AUTH_STEP_UP_REQUIRED) msg = payload.message || ''
      else msg = i18n.global.t('common.message.noPermission')
    } else if (payload?.message) {
      msg = payload.message
    } else if (status === 0 || !error.response) {
      msg = i18n.global.t('common.message.networkError')
    } else {
      msg = extractEnvelopeMessage(error.response?.data) || i18n.global.t('common.message.operationFailed')
    }
    if (!config?.silent) notify(msg)
    // 422：优先用后端下发的结构化 `data.errors[]`（全量、不截断）；
    // 缺失时（老后端 / 网关剥掉 data）才回落到从扁平 message 反解。
    const structured = status === 422 ? parseValidationErrors(payload?.data) : {}
    return Promise.reject(
      new ApiError(msg, {
        code: payload?.code,
        status,
        fieldErrors: status === 422 && Object.keys(structured).length
          ? structured
          : status === 422
            ? parseValidationMessage(payload?.message ?? '')
            : {},
        cause: error,
      }),
    )
  },
)

export async function request<T>(config: RequestOptions): Promise<T> {
  const resp = await http.request<{ code: number; data: T }>(config)
  return (resp.data as { data: T }).data
}

export async function download(config: AxiosRequestConfig, fallbackName = 'export.xlsx'): Promise<void> {
  const resp = await http.request<Blob>({
    ...config,
    responseType: 'blob',
    headers: { ...(config.headers ?? {}), Accept: 'application/octet-stream' },
  })
  // 拦截器已解析过；WeakMap 命中就不要再 `blob.text()` 读第二遍
  const parsed = parsedBlobs.get(resp as AxiosResponse) ?? (await parseBlobResponse(resp as AxiosResponse))
  if (!parsed.ok) return
  const url = URL.createObjectURL(parsed.blob)
  const a = document.createElement('a')
  a.href = url
  a.download = parsed.fileName || fallbackName
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}
