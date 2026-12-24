import { describe, expect, it } from 'vitest'
import { isSafeRoutePath, shouldNotifyUnread } from './useDesktopClient'

describe('desktop client notification helpers', () => {
  it('only notifies when unread count increases after initial baseline', () => {
    expect(shouldNotifyUnread(null, 5)).toBe(false)
    expect(shouldNotifyUnread(5, 5)).toBe(false)
    expect(shouldNotifyUnread(5, 3)).toBe(false)
    expect(shouldNotifyUnread(5, 6)).toBe(true)
    expect(shouldNotifyUnread(null, 0)).toBe(false)
  })

  it('accepts only safe internal route paths for notification navigation', () => {
    expect(isSafeRoutePath('/approval')).toBe(true)
    expect(isSafeRoutePath('//evil.com')).toBe(false)
    expect(isSafeRoutePath('https://evil.com')).toBe(false)
    expect(isSafeRoutePath('javascript:alert(1)')).toBe(false)
    expect(isSafeRoutePath('')).toBe(false)
  })
})
