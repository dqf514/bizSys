import { describe, expect, it } from 'vitest'
import {
  composeEmail,
  loadRememberPrefs,
  saveRememberPrefs,
  splitEmailByDomains,
} from './emailLogin'

describe('emailLogin helpers', () => {
  it('splits pasted email prefix and restricts suffix to allowed domains', () => {
    const domains = ['hmvic.cn', 'hmvic.com.cn']
    expect(splitEmailByDomains('ZhangSan@hmvic.cn', domains)).toEqual({ local: 'zhangsan', domain: 'hmvic.cn' })
    expect(splitEmailByDomains('foo@other.org', domains)).toEqual({ local: 'foo', domain: 'hmvic.cn' })
    expect(splitEmailByDomains('plainUser', domains)).toEqual({ local: 'plainuser', domain: 'hmvic.cn' })
    expect(splitEmailByDomains('', domains).domain).toBe('hmvic.cn')
  })

  it('composes normalized email with prefix and domain', () => {
    expect(composeEmail(' ZhangSan ', 'hmvic.cn')).toBe('zhangsan@hmvic.cn')
    expect(composeEmail('foo@bar.com', '@hmvic.com.cn')).toBe('foo@hmvic.com.cn')
    expect(composeEmail('', 'hmvic.cn')).toBe('')
  })

  it('persists and restores remembered username/email respecting checkbox state', () => {
    const mem = new Map<string, string>()
    const storage = {
      getItem: (k: string) => (mem.has(k) ? mem.get(k)! : null),
      setItem: (k: string, v: string) => { mem.set(k, String(v)) },
      removeItem: (k: string) => { mem.delete(k) },
    }
    saveRememberPrefs(storage, { rememberUser: true, username: 'manager1', email: 'Manager1@hmvic.cn' })
    const loaded = loadRememberPrefs(storage, ['hmvic.cn'])
    expect(loaded).toEqual({
      rememberUser: true,
      username: 'manager1',
      emailLocal: 'manager1',
      emailDomain: 'hmvic.cn',
    })

    // 只更新账号登录的用户名不影响已记住的邮箱
    saveRememberPrefs(storage, { rememberUser: true, username: 'leader2' })
    const afterPartial = loadRememberPrefs(storage, ['hmvic.cn'])
    expect(afterPartial.username).toBe('leader2')
    expect(afterPartial.emailLocal).toBe('manager1')

    saveRememberPrefs(storage, { rememberUser: false })
    const cleared = loadRememberPrefs(storage, ['hmvic.cn'])
    expect(cleared.username).toBe('')
    expect(cleared.emailLocal).toBe('')
    expect(cleared.rememberUser).toBe(false)
  })
})
