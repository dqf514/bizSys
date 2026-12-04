/**
 * HTTP 核心层测试。
 *
 * 此前这里只有 5 个「token 存储分档」用例 —— **refresh 单飞、20001 重放、blob 下载与
 * content-disposition 文件名解析、`toQuery` 的 filters/range 展开全部零测试**。
 * CLAUDE.md 记录的「只存 access token 导致下一轮续期 401 被踢回登录页」就是这条路径
 * 上的真实故障；不补测试，下次改 `refresh()` 仍会复发。
 *
 * 手法：给 `http` 实例与全局 `axios` 各挂一个**自定义 adapter**，从而驱动**真实的**
 * 拦截器链（不 mock 拦截器本身，否则测的就是 mock）。
 */
import axios, { type AxiosAdapter, type AxiosResponse, type InternalAxiosRequestConfig } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('element-plus', () => ({ ElMessage: { error: vi.fn() } }))
vi.mock('@/i18n', () => ({ default: { global: { t: (k: string) => k } } }))

const {
  ApiError,
  clearTokens,
  download,
  getAccessToken,
  getRefreshToken,
  http,
  isRemembered,
  parseContentDisposition,
  parseValidationMessage,
  request,
  setTokens,
  toQuery,
} = await import('./http')

/** 把 adapter 的返回值包成 axios 期望的 AxiosResponse 形状 */
function makeResponse(
  config: InternalAxiosRequestConfig,
  data: unknown,
  status = 200,
  headers: Record<string, string> = {},
): AxiosResponse {
  return { data, status, statusText: '', headers, config }
}

/**
 * 构造一个「抛 HTTP 错误」的 adapter 响应（走失败拦截器）。
 *
 * ⚠️ axios 1.x 的 `dispatchRequest.onAdapterRejection` **不会**给 reason 补 `config`，
 * 也不会给 `reason.response` 补 `config` —— 真实 adapter（xhr/http）是自己带上的。
 * 这里必须手动补，否则失败拦截器里的 `error.config` / `error.response.config` 恒为
 * undefined，401 续期分支与 blob 分支都进不去（测出来的是「拦截器没跑」而不是真行为）。
 */
function httpError(status: number, data: unknown, config: InternalAxiosRequestConfig) {
  const err = new Error(`Request failed with status code ${status}`) as Error & {
    response?: unknown
    config?: unknown
    isAxiosError?: boolean
  }
  err.isAxiosError = true
  err.config = config
  err.response = { status, statusText: '', headers: {}, data, config }
  return err
}

let originalHttpAdapter: unknown
let originalGlobalAdapter: unknown

beforeEach(() => {
  localStorage.clear()
  sessionStorage.clear()
  originalHttpAdapter = http.defaults.adapter
  originalGlobalAdapter = axios.defaults.adapter
})

afterEach(() => {
  http.defaults.adapter = originalHttpAdapter as AxiosAdapter
  axios.defaults.adapter = originalGlobalAdapter as AxiosAdapter
  vi.restoreAllMocks()
})

/* ------------------------------------------------------------------ */
/* 1. toQuery：filters / range 展开                                    */
/* ------------------------------------------------------------------ */

describe('toQuery', () => {
  it('flattens filters and range objects into bracketed keys', () => {
    expect(
      toQuery({
        page: 1,
        size: 20,
        q: 'keyword',
        filters: { customer_id: '1,2', status: 'draft' },
        range: { end_date: '2026-01-01|2026-12-31' },
      }),
    ).toEqual({
      page: '1',
      size: '20',
      q: 'keyword',
      'filters[customer_id]': '1,2',
      'filters[status]': 'draft',
      'range[end_date]': '2026-01-01|2026-12-31',
    })
  })

  it('drops empty / null / undefined values at both levels', () => {
    expect(
      toQuery({
        page: 1,
        q: '',
        status: null,
        missing: undefined,
        filters: { a: '', b: null, c: 'x' },
        range: { d: '' },
      }),
    ).toEqual({ page: '1', 'filters[c]': 'x' })
  })

  it('passes scalar arrays and non-object values through String()', () => {
    expect(toQuery({ ids: [1, 2], flag: false, zero: 0 })).toEqual({
      ids: '1,2',
      flag: 'false',
      zero: '0',
    })
  })
})

/* ------------------------------------------------------------------ */
/* 2. content-disposition 文件名解析                                    */
/* ------------------------------------------------------------------ */

describe('parseContentDisposition', () => {
  it('reads a plain quoted filename', () => {
    // 这里就是要测非 ASCII 文件名的解码，所以字面量必须保留中文
    expect(parseContentDisposition('attachment; filename="台账.xlsx"')).toBe('台账.xlsx') // scan-literal-ignore
  })

  it('reads and decodes an RFC 5987 filename*', () => {
    expect(parseContentDisposition("attachment; filename*=UTF-8''%E6%8A%A5%E5%91%8A.xlsx")).toBe(
      '报告.xlsx', // scan-literal-ignore: 断言的是 RFC 5987 解码结果
    )
  })

  it('returns an empty string when the header is absent (so fallbackName applies)', () => {
    // 旧实现此时返回 'export.xlsx'，把 download() 的 fallbackName 变成死参数
    expect(parseContentDisposition('')).toBe('')
    expect(parseContentDisposition('attachment')).toBe('')
  })

  it('falls back to the raw token when percent-decoding fails', () => {
    expect(parseContentDisposition('attachment; filename="%E0%A4%A"')).toBe('%E0%A4%A')
  })
})

/* ------------------------------------------------------------------ */
/* 3. 422 字段级错误还原                                                */
/* ------------------------------------------------------------------ */

describe('parseValidationMessage', () => {
  it('splits the backend flattened message into field → reason', () => {
    expect(parseValidationMessage('formId: Input should be a valid integer; data: Field required')).toEqual(
      {
        formId: 'Input should be a valid integer',
        data: 'Field required',
      },
    )
  })

  it('also exposes the camelCase alias of a snake_case field', () => {
    const out = parseValidationMessage('host_user_id: Field required')
    expect(out.host_user_id).toBe('Field required')
    expect(out.hostUserId).toBe('Field required')
  })

  it('keeps only the first error per field', () => {
    expect(parseValidationMessage('q: too long; q: bad charset')).toEqual({ q: 'too long' })
  })

  it('ignores segments that are not "field: reason"', () => {
    expect(parseValidationMessage('validation failed')).toEqual({})
    expect(parseValidationMessage('')).toEqual({})
  })
})

/* ------------------------------------------------------------------ */
/* 4. refresh 单飞 + 20001 重放                                         */
/* ------------------------------------------------------------------ */

describe('token refresh', () => {
  it('refreshes once for concurrent 401s and replays both with the new token', async () => {
    setTokens('old-access', 'old-refresh', true)

    let refreshCalls = 0
    axios.defaults.adapter = (async (config) => {
      refreshCalls += 1
      return makeResponse(config, {
        code: 0,
        data: { access_token: 'new-access', refresh_token: 'new-refresh' },
      })
    }) as AxiosAdapter

    const seenAuth: (string | undefined)[] = []
    http.defaults.adapter = (async (config) => {
      const auth = (config.headers as Record<string, string> | undefined)?.Authorization
      seenAuth.push(auth)
      if (auth === 'Bearer old-access') {
        throw httpError(401, { code: 20001, message: 'unauthorized' }, config)
      }
      return makeResponse(config, { code: 0, data: { ok: true } })
    }) as AxiosAdapter

    const [a, b] = await Promise.all([
      request<{ ok: boolean }>({ url: '/a', method: 'get' }),
      request<{ ok: boolean }>({ url: '/b', method: 'get' }),
    ])

    expect(a).toEqual({ ok: true })
    expect(b).toEqual({ ok: true })
    // 单飞：两个并发 401 只换一次 token
    expect(refreshCalls).toBe(1)
    // 轮换后的 refresh token 必须存回去，否则下一轮续期会用已吊销的旧 token
    expect(getAccessToken()).toBe('new-access')
    expect(getRefreshToken()).toBe('new-refresh')
    expect(isRemembered()).toBe(true)
    expect(seenAuth.filter((h) => h === 'Bearer new-access')).toHaveLength(2)
  })

  it('replays an envelope code 20001 returned with HTTP 200', async () => {
    setTokens('old-access', 'old-refresh', true)

    axios.defaults.adapter = (async (config) =>
      makeResponse(config, {
        code: 0,
        data: { access_token: 'new-access', refresh_token: 'new-refresh' },
      })) as AxiosAdapter

    let attempts = 0
    http.defaults.adapter = (async (config) => {
      attempts += 1
      if (attempts === 1) {
        return makeResponse(config, { code: 20001, message: 'unauthorized' })
      }
      return makeResponse(config, { code: 0, data: { replayed: true } })
    }) as AxiosAdapter

    await expect(request<{ replayed: boolean }>({ url: '/x', method: 'get' })).resolves.toEqual({
      replayed: true,
    })
    expect(attempts).toBe(2)
  })

  it('does not retry a second time when the replay still fails (no infinite loop)', async () => {
    setTokens('old-access', 'old-refresh', true)

    axios.defaults.adapter = (async (config) =>
      makeResponse(config, {
        code: 0,
        data: { access_token: 'new-access', refresh_token: 'new-refresh' },
      })) as AxiosAdapter

    let attempts = 0
    http.defaults.adapter = (async (config) => {
      attempts += 1
      return makeResponse(config, { code: 20001, message: 'unauthorized' })
    }) as AxiosAdapter

    await expect(request({ url: '/x', method: 'get' })).rejects.toBeInstanceOf(ApiError)
    // 第一次 20001 → 刷新 + 重放；重放仍 20001 → 不再重试
    expect(attempts).toBe(2)
  })

  it('rejects with an ApiError carrying code and status for non-auth envelope errors', async () => {
    http.defaults.adapter = (async (config) =>
      makeResponse(config, { code: 70005, message: 'flow enabled, manual pass-through forbidden' })) as AxiosAdapter

    await expect(request({ url: '/x', method: 'get' })).rejects.toMatchObject({
      name: 'ApiError',
      code: 70005,
      message: 'flow enabled, manual pass-through forbidden',
    })
  })

  it('surfaces 422 field errors on the rejected ApiError', async () => {
    http.defaults.adapter = (async (config) => {
      throw httpError(422, {
        code: 10001,
        message: 'formId: Input should be a valid integer; data: Field required',
      }, config)
    }) as AxiosAdapter

    const err = await request({ url: '/x', method: 'post' }).catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as InstanceType<typeof ApiError>).status).toBe(422)
    expect((err as InstanceType<typeof ApiError>).fieldErrors).toEqual({
      formId: 'Input should be a valid integer',
      data: 'Field required',
    })
  })
})

/* ------------------------------------------------------------------ */
/* 5. blob 下载                                                        */
/* ------------------------------------------------------------------ */

describe('download', () => {
  let clicked: HTMLAnchorElement[] = []

  beforeEach(() => {
    clicked = []
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: vi.fn(() => 'blob:mock'),
      revokeObjectURL: vi.fn(),
    })
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push(this)
    })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('uses the server filename from content-disposition', async () => {
    http.defaults.adapter = (async (config) =>
      makeResponse(config, new Blob(['x']), 200, {
        'content-disposition': 'attachment; filename="台账.xlsx"', // scan-literal-ignore
      })) as AxiosAdapter

    await download({ url: '/admin/dicts/export', method: 'get' }, 'dicts.xlsx')
    expect(clicked).toHaveLength(1)
    expect(clicked[0]?.download).toBe('台账.xlsx') // scan-literal-ignore
  })

  it('falls back to fallbackName when the header is absent', async () => {
    // 旧实现 parseBlobResponse 无头时返回 'export.xlsx'，`parsed.fileName || fallbackName`
    // 永远取前者 —— 调用方传的 'depts.xlsx' / 'customer-template.xlsx' 全部无效
    http.defaults.adapter = (async (config) =>
      makeResponse(config, new Blob(['x']), 200, {})) as AxiosAdapter

    await download({ url: '/admin/depts/export', method: 'get' }, 'depts.xlsx')
    expect(clicked[0]?.download).toBe('depts.xlsx')
  })

  it('rejects with ApiError when the blob actually carries an error envelope', async () => {
    http.defaults.adapter = (async (config) =>
      makeResponse(
        config,
        new Blob([JSON.stringify({ code: 30006, message: 'retention period active' })], {
          type: 'application/json',
        }),
        200,
        {},
      )) as AxiosAdapter

    await expect(
      download({ url: '/admin/recycle/export', method: 'get' }, 'recycle.xlsx'),
    ).rejects.toMatchObject({ name: 'ApiError', code: 30006 })
    expect(clicked).toHaveLength(0)
  })
})

/* ------------------------------------------------------------------ */
/* 6. token 存储分档（原有用例保留）                                     */
/* ------------------------------------------------------------------ */

describe('token storage', () => {
  it('keeps a remembered session in localStorage', () => {
    setTokens('a1', 'r1', true)
    expect(localStorage.getItem('bs.access_token')).toBe('a1')
    expect(sessionStorage.getItem('bs.access_token')).toBeNull()
    expect(getAccessToken()).toBe('a1')
    expect(getRefreshToken()).toBe('r1')
    expect(isRemembered()).toBe(true)
  })

  it('keeps a session-scoped login in sessionStorage', () => {
    setTokens('a2', 'r2', false)
    expect(sessionStorage.getItem('bs.access_token')).toBe('a2')
    expect(localStorage.getItem('bs.access_token')).toBeNull()
    expect(getAccessToken()).toBe('a2')
    expect(isRemembered()).toBe(false)
  })

  it('clears the other store when switching mode', () => {
    setTokens('a1', 'r1', true)
    setTokens('a2', 'r2', false)
    expect(localStorage.getItem('bs.access_token')).toBeNull()
    expect(localStorage.getItem('bs.refresh_token')).toBeNull()
    expect(sessionStorage.getItem('bs.access_token')).toBe('a2')
  })

  it('reads legacy sessions that only live in localStorage', () => {
    localStorage.setItem('bs.access_token', 'legacy')
    localStorage.setItem('bs.refresh_token', 'legacy-r')
    expect(getAccessToken()).toBe('legacy')
    expect(getRefreshToken()).toBe('legacy-r')
    expect(isRemembered()).toBe(true)
  })

  it('clearTokens removes tokens from both stores', () => {
    setTokens('a1', 'r1', true)
    clearTokens()
    expect(getAccessToken()).toBe('')
    expect(getRefreshToken()).toBe('')
    expect(localStorage.getItem('bs.access_token')).toBeNull()
    expect(sessionStorage.getItem('bs.access_token')).toBeNull()
  })
})
