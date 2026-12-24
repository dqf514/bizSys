export const DEFAULT_SERVER_URL = 'https://portal.hmvic.cn'
import crypto from 'node:crypto'

/**
 * 规范化用户输入的服务器地址：
 * - 缺省协议补 http://（本机内网 HTTP 部署常见）
 * - 只接受 http/https，拒绝嵌入用户名密码
 * - 去掉末尾斜杠，以及用户顺手粘贴进去的 /api 或 /api/v1 后缀
 */
export function normalizeServerUrl(raw: string): string {
  let s = (raw || '').trim()
  if (!s) throw new Error('服务器地址不能为空')
  if (!/^https?:\/\//i.test(s)) {
    if (/^[a-z][a-z0-9+.-]*:/i.test(s)) throw new Error('服务器地址仅支持 http:// 或 https://')
    s = `http://${s}`
  }
  let u: URL
  try {
    u = new URL(s)
  } catch {
    throw new Error('服务器地址格式不正确')
  }
  if (u.protocol !== 'http:' && u.protocol !== 'https:') throw new Error('服务器地址仅支持 http:// 或 https://')
  if (u.username || u.password) throw new Error('服务器地址请勿包含用户名或密码')
  if (!u.hostname || u.hostname.includes(' ')) throw new Error('服务器地址格式不正确')
  let p = u.pathname.replace(/\/+$/, '')
  p = p.replace(/\/api(\/v1)?$/i, '').replace(/\/+$/, '')
  return `${u.protocol}//${u.host}${p}`
}

/** 每个服务器地址使用独立的 Electron session partition，防止跨服务器串 token */
export function partitionForServer(serverUrl: string): string {
  const hash = crypto.createHash('sha256').update(serverUrl).digest('hex').slice(0, 16)
  return `persist:bizsys-${hash}`
}

export interface AppConfig {
  serverUrl: string
}

export function parseStoredConfig(raw: string): Partial<AppConfig> {
  try {
    const obj = JSON.parse(raw) as Record<string, unknown>
    if (typeof obj.serverUrl === 'string') return { serverUrl: obj.serverUrl }
    return {}
  } catch {
    return {}
  }
}
