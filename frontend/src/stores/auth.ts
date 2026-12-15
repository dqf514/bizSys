import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { setTokens, clearTokens, getAccessToken, getRefreshToken } from '@/api/http'
import * as authApi from '@/api/auth'
import type { LoginOutcome, MenuNode, UserProfile } from '@/api/types'
import { resetRoutes, registerMenuRoutes } from '@/router'
import { useTabsStore } from './tabs'
import { useThemeStore } from './theme'

function normalizeUser(raw: UserProfile): UserProfile {
  return {
    ...raw,
    deptId: raw.deptId ?? raw.dept_id ?? null,
    deptName: raw.deptName ?? raw.dept_name ?? null,
    avatarUrl: raw.avatarUrl ?? raw.avatar_url ?? '',
    perms: raw.perms ?? [],
    roles: raw.roles ?? [],
  }
}

export const useAuthStore = defineStore('auth', () => {
  const token = ref(getAccessToken())
  const refreshToken = ref(getRefreshToken())
  const user = ref<UserProfile | null>(null)
  const perms = ref<string[]>([])
  const menus = ref<MenuNode[]>([])
  const allMenuPaths = ref<string[]>([])
  /** SSO 联合认证总开关（/auth/me 下发）：侧栏「流程与办公」分区据此注入会议入口 */
  const ssoMeetingEnabled = ref(false)
  const loaded = ref(false)

  const isSuper = computed(() => (user.value?.roles ?? []).includes('super'))
  const isLoggedIn = computed(() => Boolean(token.value))
  /** B14：邮箱自助注册的「待开通」账号（无部门、无任何权限点），路由守卫据此引导到等待开通页 */
  const isPending = computed(() => Boolean(user.value?.pendingActivation))

  function hasPerm(code: string): boolean {
    if (!code) return true
    if (isSuper.value) return true
    return perms.value.includes(code)
  }

  function applySession(data: {
    access_token: string
    refresh_token?: string
    user: UserProfile
    menus?: MenuNode[]
    remember?: boolean
  }) {
    token.value = data.access_token
    if (data.refresh_token) refreshToken.value = data.refresh_token
    setTokens(data.access_token, data.refresh_token, data.remember !== false)
    user.value = normalizeUser(data.user)
    perms.value = user.value.perms ?? []
    menus.value = data.menus ?? user.value.menus ?? []
    const theme = useThemeStore()
    theme.applyFromPrefs(user.value.prefs)
    loaded.value = true
  }

  async function doLogin(
    username: string,
    password: string,
    captcha: { captchaId: string; captchaText: string },
    remember = true,
  ): Promise<LoginOutcome> {
    const data = await authApi.login(username, password, captcha, remember)
    if ('mfaRequired' in data) return data
    applySession({
      access_token: data.access_token,
      refresh_token: data.refresh_token,
      user: data.user,
      remember,
    })
    // menus come from /auth/me
    await fetchMe()
    return data
  }

  /** MFA 第二步：验证码通过后才算真正登录（remember 沿用登录页勾选） */
  async function doMfaVerify(mfaToken: string, code: string, remember = true) {
    const data = await authApi.mfaVerify(mfaToken, code)
    applySession({
      access_token: data.access_token,
      refresh_token: data.refresh_token,
      user: data.user,
      remember,
    })
    await fetchMe()
  }

  /**
   * B14：邮箱验证码登录。
   * 未登记的白名单邮箱在开启自动注册时「登录即注册」——建出来的账号挂着 pending 角色、
   * 没有部门也没有任何权限点（`user.pendingActivation`），必须由管理员开通后才能用系统。
   */
  async function doEmailLogin(email: string, code: string, remember = true) {
    const data = await authApi.emailLogin(email, code, remember)
    applySession({
      access_token: data.access_token,
      refresh_token: data.refresh_token,
      user: data.user,
      remember: data.remember ?? remember,
    })
    await fetchMe()
    return data
  }

  async function doWecomLogin(code: string, state: string) {
    const data = await authApi.wecomCallback(code, state)
    applySession({
      access_token: data.access_token,
      refresh_token: data.refresh_token,
      user: data.user,
      remember: true,
    })
    await fetchMe()
  }

  async function fetchMe() {
    const profile = normalizeUser(await authApi.me())
    user.value = profile
    perms.value = profile.perms ?? []
    menus.value = profile.menus ?? []
    allMenuPaths.value = profile.allMenuPaths ?? []
    ssoMeetingEnabled.value = Boolean(profile.ssoMeetingEnabled)
    const theme = useThemeStore()
    theme.applyFromPrefs(profile.prefs)
    loaded.value = true
    return profile
  }

  async function tryRestore() {
    if (!token.value) return false
    try {
      await fetchMe()
      return true
    } catch {
      clearTokens()
      token.value = ''
      refreshToken.value = ''
      user.value = null
      return false
    }
  }

  /** re-pull menus and re-register dynamic routes so menu edits apply without re-login */
  async function refreshMenus() {
    await fetchMe()
    resetRoutes()
    registerMenuRoutes(menus.value)
  }

  async function doLogout() {
    try {
      // 从存储取当前 refresh token（刷新会轮换，store 里的可能是旧的）
      await authApi.logout(getRefreshToken() || undefined)
    } catch {
      /* ignore */
    }
    clearLocalSession()
  }

  /**
   * **只清本地**，不发任何请求。
   *
   * 用于跨标签同步：另一个标签登出后，本标签收到 `storage` 事件（`bs.access_token` 被删）。
   * 此时本标签的 refresh token 已被服务端吊销，再调 `logout()` 只会 401；
   * 但若什么都不做，B 标签仍显示已登录 UI，直到下一次请求 401 才被 `handleAuthFailure`
   * 整页 `location.href='/login'` —— **正在填的表单直接丢失**。
   */
  function clearLocalSession() {
    clearTokens()
    token.value = ''
    refreshToken.value = ''
    user.value = null
    perms.value = []
    menus.value = []
    allMenuPaths.value = []
    ssoMeetingEnabled.value = false
    loaded.value = false
    // drop dynamic routes and tab state so the next session starts clean
    resetRoutes()
    useTabsStore().reset()
  }

  /** sync current theme/locale prefs to server after login */
  async function syncPrefs() {
    const theme = useThemeStore()
    try {
      await authApi.updatePrefs({
        theme: theme.theme,
        locale: theme.locale,
        density: theme.density,
        accent: theme.accent,
      })
    } catch {
      /* optional */
    }
  }

  return {
    token,
    refreshToken,
    user,
    perms,
    menus,
    allMenuPaths,
    ssoMeetingEnabled,
    loaded,
    isSuper,
    isLoggedIn,
    isPending,
    hasPerm,
    doLogin,
    doMfaVerify,
    doEmailLogin,
    doWecomLogin,
    fetchMe,
    tryRestore,
    refreshMenus,
    doLogout,
    clearLocalSession,
    syncPrefs,
    applySession,
  }
})
