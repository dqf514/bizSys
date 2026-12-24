export interface RememberedLoginPrefs {
  rememberUser: boolean
  username: string
  emailLocal: string
  emailDomain: string
}

export const REMEMBER_FLAG_KEY = 'bs.login.rememberUser'
export const REMEMBER_USERNAME_KEY = 'bs.login.savedUsername'
export const REMEMBER_EMAIL_KEY = 'bs.login.savedEmail'

/** 按系统允许的域名白名单拆分邮箱：用户粘贴完整邮箱时取前缀，后缀不在下拉选项中则回落第一个允许后缀 */
export function splitEmailByDomains(raw: string, domains: string[]): { local: string; domain: string } {
  const clean = (raw || '').trim().toLowerCase()
  const allowed = domains.map((d) => d.toLowerCase().replace(/^@+/, '')).filter(Boolean)
  const fallback = allowed[0] ?? ''
  const at = clean.lastIndexOf('@')
  if (at > 0 && at < clean.length - 1) {
    const local = clean.slice(0, at).replace(/\s+/g, '')
    const dom = clean.slice(at + 1)
    return { local, domain: allowed.includes(dom) ? dom : fallback }
  }
  return { local: clean.replace(/@.*$/, '').replace(/\s+/g, ''), domain: fallback }
}

/** 拼成提交后端的标准邮箱（前缀防带 @，后缀只取域名） */
export function composeEmail(local: string, domain: string): string {
  const l = ((local || '').trim().toLowerCase().split('@')[0] ?? '').replace(/\s+/g, '')
  const d = (domain || '').trim().toLowerCase().replace(/^@+/, '').replace(/@.*$/, '')
  return l && d ? `${l}@${d}` : ''
}

export function loadRememberPrefs(storage: Pick<Storage, 'getItem'>, domains: string[]): RememberedLoginPrefs {
  const rawFlag = storage.getItem(REMEMBER_FLAG_KEY)
  const rememberUser = rawFlag !== '0'
  const savedEmail = storage.getItem(REMEMBER_EMAIL_KEY) || ''
  const split = splitEmailByDomains(savedEmail, domains)
  return {
    rememberUser,
    username: rememberUser ? storage.getItem(REMEMBER_USERNAME_KEY) || '' : '',
    emailLocal: rememberUser ? split.local : '',
    emailDomain: split.domain,
  }
}

export function saveRememberPrefs(
  storage: Pick<Storage, 'setItem' | 'removeItem'>,
  opts: { rememberUser: boolean; username?: string; email?: string },
): void {
  storage.setItem(REMEMBER_FLAG_KEY, opts.rememberUser ? '1' : '0')
  if (!opts.rememberUser) {
    storage.removeItem(REMEMBER_USERNAME_KEY)
    storage.removeItem(REMEMBER_EMAIL_KEY)
    return
  }
  if (opts.username !== undefined) {
    const u = opts.username.trim()
    if (u) storage.setItem(REMEMBER_USERNAME_KEY, u)
    else storage.removeItem(REMEMBER_USERNAME_KEY)
  }
  if (opts.email !== undefined) {
    const em = opts.email.trim().toLowerCase()
    if (em) storage.setItem(REMEMBER_EMAIL_KEY, em)
    else storage.removeItem(REMEMBER_EMAIL_KEY)
  }
}
