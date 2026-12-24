<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onMounted, onUnmounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { Download, Setting } from '@element-plus/icons-vue'
import { getDesktopBridge } from '@/composables/useDesktopClient'
import { composeEmail, loadRememberPrefs, saveRememberPrefs, splitEmailByDomains } from './utils/emailLogin'
import { useAuthStore } from '@/stores/auth'
import { registerMenuRoutes } from '@/router'
import { useThemeStore } from '@/stores/theme'
import { DEFAULT_CLIENT_DOWNLOAD_URL, useBrandingStore } from '@/stores/branding'
import { getCaptcha, mfaSend, sendEmailCode, wecomQrUrl } from '@/api/auth'
import { portalLogin, portalMe } from '@/api/portal'
import type { MfaChannel } from '@/api/types'

const WindTunnelScene = defineAsyncComponent(() => import('./components/WindTunnelScene.vue'))

const { t, locale } = useI18n()
const auth = useAuthStore()
const theme = useThemeStore()
const branding = useBrandingStore()
const clientDownloadUrl = computed(() => branding.clientDownloadUrl || DEFAULT_CLIENT_DOWNLOAD_URL)
const isDesktopApp = computed(() => getDesktopBridge() !== null)

function openServerSetup() {
  void getDesktopBridge()?.openServerSetup?.()
}
const router = useRouter()
const route = useRoute()

/** 员工 / 合作方 分段（合作方登录内嵌本页，走独立 portal token） */
const kind = ref<'staff' | 'partner'>(route.query.tab === 'partner' ? 'partner' : 'staff')
const activeTab = ref('account')
const loading = ref(false)
const wecomLoading = ref(false)
const form = reactive({ username: '', password: '', captchaText: '' })
const partnerForm = reactive({ username: '', password: '' })
const partnerLoading = ref(false)
/** 「记住登录状态」：勾选 = 30 天内免登录（跨浏览器重启）；不勾选 = 仅本次浏览器会话 */
const remember = ref(true)

// 3D 风洞场景延后到首屏稳定后再加载；减少动态效果 / 省流模式下只用静态渐变 + SVG 背景
const sceneReady = ref(false)
let sceneTimer: number | undefined

onMounted(() => {
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  const saveData = (navigator as Navigator & { connection?: { saveData?: boolean } }).connection?.saveData
  if (reduced || saveData) return
  sceneTimer = window.setTimeout(() => {
    sceneReady.value = true
  }, 800)
})

onUnmounted(() => window.clearTimeout(sceneTimer))

async function doPartnerLogin() {
  if (!partnerForm.username.trim() || !partnerForm.password) {
    ElMessage.warning(t('common.form.required'))
    return
  }
  partnerLoading.value = true
  try {
    await portalLogin(partnerForm.username.trim(), partnerForm.password)
    await portalMe()
    const redirect = (route.query.redirect as string) || '/portal/tenders'
    router.replace(redirect)
  } catch {
    /* portalHttp notifies */
  } finally {
    partnerLoading.value = false
  }
}

const siteName = computed(() => branding.siteName || t('common.app.short'))
const logoSrc = computed(() => branding.logoUrl || '')
const year = new Date().getFullYear()

// ---- 图形验证码（一次性，任何登录尝试后即失效，失败必须刷新） ----
const captchaId = ref('')
const captchaSvg = ref('')
const captchaImgUrl = computed(() =>
  captchaSvg.value ? `data:image/svg+xml;utf8,${encodeURIComponent(captchaSvg.value)}` : '',
)

async function loadCaptcha() {
  try {
    const data = await getCaptcha()
    captchaId.value = data.captchaId
    captchaSvg.value = data.svg
  } catch {
    /* http notifies */
  }
}

// ---- MFA 二步验证 ----
const mfa = reactive({
  active: false,
  token: '',
  channels: [] as MfaChannel[],
  channel: '' as '' | 'sms' | 'email',
  code: '',
  sending: false,
  countdown: 0,
  debugCode: '',
})
let countdownTimer: number | undefined

function startCountdown(seconds: number) {
  mfa.countdown = seconds
  window.clearInterval(countdownTimer)
  countdownTimer = window.setInterval(() => {
    mfa.countdown -= 1
    if (mfa.countdown <= 0) window.clearInterval(countdownTimer)
  }, 1000)
}

onUnmounted(() => window.clearInterval(countdownTimer))

// ---- B14 邮箱验证码登录（仅品牌接口返回 emailLoginEnabled 时渲染该页签） ----
const emailForm = reactive({ code: '' })
const emailLocal = ref('')
const emailDomain = ref('')
const rememberUser = ref(true)

function saveRememberCredentials(source: 'account' | 'email') {
  try {
    if (source === 'account') {
      saveRememberPrefs(localStorage, { rememberUser: rememberUser.value, username: form.username })
    } else {
      saveRememberPrefs(localStorage, {
        rememberUser: rememberUser.value,
        email: composeEmail(emailLocal.value, emailDomain.value),
      })
    }
  } catch {
    /* 隐私模式等存储不可写时不影响登录 */
  }
}

function onRememberUserChange() {
  try {
    saveRememberPrefs(localStorage, { rememberUser: rememberUser.value })
  } catch {
    /* ignore */
  }
}

function onEmailLocalBlur(e: FocusEvent) {
  if (!emailLocal.value.includes('@')) return
  const target = e.target as HTMLInputElement | null
  const parts = splitEmailByDomains(emailLocal.value, branding.emailDomains)
  emailLocal.value = parts.local
  if (parts.domain) emailDomain.value = parts.domain
  if (target) void nextTick(() => { target.scrollLeft = 0 })
}
const emailSending = ref(false)
const emailLoading = ref(false)
const emailCountdown = ref(0)
const emailDebugCode = ref('')
let emailTimer: number | undefined

function startEmailCountdown(seconds: number) {
  emailCountdown.value = seconds
  window.clearInterval(emailTimer)
  emailTimer = window.setInterval(() => {
    emailCountdown.value -= 1
    if (emailCountdown.value <= 0) window.clearInterval(emailTimer)
  }, 1000)
}

onUnmounted(() => window.clearInterval(emailTimer))

async function sendEmailLoginCode() {
  const email = composeEmail(emailLocal.value, emailDomain.value)
  if (!emailLocal.value.trim() || !emailDomain.value || !email) {
    ElMessage.warning(t('auth.login.emailRequired'))
    return
  }
  emailSending.value = true
  try {
    const r = await sendEmailCode(email)
    emailDebugCode.value = r.debugCode ?? ''
    startEmailCountdown(r.cooldown || 60)
    ElMessage.success(t('auth.login.emailCodeSent', { target: r.target }))
  } catch {
    /* http notifies */
  } finally {
    emailSending.value = false
  }
}

async function doEmailLogin() {
  const email = composeEmail(emailLocal.value, emailDomain.value)
  if (!emailLocal.value.trim() || !emailDomain.value || !email) {
    ElMessage.warning(t('auth.login.emailRequired'))
    return
  }
  if (!/^\d{6}$/.test(emailForm.code)) {
    ElMessage.warning(t('auth.login.emailCodeRequired'))
    return
  }
  emailLoading.value = true
  try {
    await auth.doEmailLogin(email, emailForm.code, remember.value)
    saveRememberCredentials('email')
    // 自助注册的「待开通」账号没有部门与任何权限 → 只进等待开通页
    if (auth.user?.pendingActivation) {
      router.replace('/pending')
      return
    }
    await afterLogin()
  } catch {
    /* http notifies；验证码一次性，失败后清空重填 */
    emailForm.code = ''
  } finally {
    emailLoading.value = false
  }
}

async function afterLogin() {
  registerMenuRoutes(auth.menus)
  await auth.syncPrefs()
  const redirect = (route.query.redirect as string) || '/workbench'
  router.replace(redirect)
}

async function doLogin() {
  if (!form.username.trim()) {
    ElMessage.warning(t('auth.login.usernameRequired'))
    return
  }
  if (!form.password) {
    ElMessage.warning(t('auth.login.passwordRequired'))
    return
  }
  if (!form.captchaText.trim()) {
    ElMessage.warning(t('auth.login.captchaRequired'))
    return
  }
  loading.value = true
  try {
    const data = await auth.doLogin(
      form.username.trim(),
      form.password,
      {
        captchaId: captchaId.value,
        captchaText: form.captchaText.trim(),
      },
      remember.value,
    )
    if ('mfaRequired' in data && data.mfaRequired) {
      mfa.active = true
      mfa.token = data.mfaToken
      mfa.channels = data.channels
      mfa.channel = data.channels[0]?.channel ?? ''
      mfa.code = ''
      mfa.debugCode = ''
      return
    }
    saveRememberCredentials('account')
    await afterLogin()
  } catch {
    /* http notifies；验证码一次性，失败后强制刷新 */
    form.captchaText = ''
    await loadCaptcha()
  } finally {
    loading.value = false
  }
}

async function sendMfaCode() {
  if (!mfa.channel) return
  mfa.sending = true
  try {
    const r = await mfaSend(mfa.token, mfa.channel)
    mfa.debugCode = r.debugCode ?? ''
    startCountdown(r.cooldown || 60)
    ElMessage.success(t('auth.mfa.codeSent'))
  } catch {
    /* http notifies */
  } finally {
    mfa.sending = false
  }
}

async function verifyMfa() {
  if (!/^\d{6}$/.test(mfa.code)) {
    ElMessage.warning(t('auth.mfa.codeRequired'))
    return
  }
  loading.value = true
  try {
    await auth.doMfaVerify(mfa.token, mfa.code, remember.value)
    saveRememberCredentials('account')
    await afterLogin()
  } catch {
    /* http notifies；停留在二步验证 */
  } finally {
    loading.value = false
  }
}

function backToPassword() {
  mfa.active = false
  mfa.token = ''
  mfa.code = ''
  mfa.debugCode = ''
  form.captchaText = ''
  void loadCaptcha()
}

async function goWecomQr() {
  wecomLoading.value = true
  try {
    const { url } = await wecomQrUrl(`${window.location.origin}/login`)
    window.location.href = url
  } catch {
    /* http notifies */
    wecomLoading.value = false
  }
}

/** 企微扫码授权后重定向回 /login?code=...&state=... */
async function handleWecomCallback() {
  const code = route.query.code as string
  const state = route.query.state as string
  if (!code || !state) return false
  wecomLoading.value = true
  activeTab.value = 'wecom'
  try {
    await auth.doWecomLogin(code, state)
    await afterLogin()
    return true
  } catch {
    /* http notifies；停留在登录页 */
    return false
  } finally {
    wecomLoading.value = false
  }
}

onMounted(async () => {
  await branding.load()
  try {
    const saved = loadRememberPrefs(localStorage, branding.emailDomains)
    rememberUser.value = saved.rememberUser
    if (saved.username) form.username = saved.username
    if (saved.emailLocal) emailLocal.value = saved.emailLocal
    emailDomain.value = branding.emailDomains.includes(saved.emailDomain)
      ? saved.emailDomain
      : (branding.emailDomains[0] ?? '')
  } catch {
    emailDomain.value = branding.emailDomains[0] ?? ''
  }
  const qTab = typeof route.query.tab === 'string' ? route.query.tab : ''
  if (qTab === 'wecom') activeTab.value = 'wecom'
  else if (qTab !== 'account' && branding.emailLoginEnabled) activeTab.value = 'email'
  else activeTab.value = 'account'
  await loadCaptcha()
  await handleWecomCallback()
})

function switchLang() {
  theme.setAppLocale(locale.value === 'zh-CN' ? 'en-US' : 'zh-CN')
}
</script>

<template>
  <div class="login-page">
    <a
      v-if="!isDesktopApp"
      class="client-download-entry"
      :href="clientDownloadUrl"
      target="_blank"
      rel="noopener noreferrer"
      :title="t('common.client.downloadTip')"
      :aria-label="t('common.client.download')"
    >
      <el-icon><Download /></el-icon>
      <span>{{ t('common.client.download') }}</span>
    </a>
    <button
      v-else
      type="button"
      class="server-settings-entry"
      :title="t('common.client.serverSettingsTip')"
      :aria-label="t('common.client.serverSettings')"
      @click="openServerSetup"
    >
      <el-icon><Setting /></el-icon>
      <span>{{ t('common.client.serverSettings') }}</span>
    </button>
    <div class="login-main">
      <!-- 左侧品牌区：深色渐变 + 风洞流光场景（Three.js）；WebGL 不可用时回落到插槽里的静态 SVG -->
      <aside class="brand-zone" aria-hidden="false">
        <svg v-if="!sceneReady" class="brand-deco" viewBox="0 0 800 600" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <g stroke="#ffffff" stroke-opacity="0.07" stroke-width="1">
            <line v-for="x in 9" :key="`sx${x}`" :x1="x * 90 - 40" y1="330" :x2="x * 90 - 40" y2="620" />
            <line v-for="y in 4" :key="`sy${y}`" x1="0" :y1="330 + y * 70" x2="820" :y2="330 + y * 70" />
          </g>
          <g fill="none" stroke="rgba(255,255,255,0.22)" stroke-width="1.2">
            <path d="M-40 400 C 180 372, 420 428, 840 386" />
            <path d="M-40 448 C 200 418, 460 474, 840 432" />
            <path d="M-40 496 C 220 466, 500 520, 840 476" />
            <path d="M-40 544 C 240 514, 540 564, 840 522" />
          </g>
        </svg>
        <component :is="WindTunnelScene" v-if="sceneReady">
          <svg class="brand-deco" viewBox="0 0 800 600" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
            <defs>
              <linearGradient id="streamFade" x1="0" y1="0" x2="1" y2="0">
                <stop offset="0" stop-color="#ffffff" stop-opacity="0" />
                <stop offset="0.5" stop-color="#ffffff" stop-opacity="0.55" />
                <stop offset="1" stop-color="#ffffff" stop-opacity="0" />
              </linearGradient>
            </defs>
            <!-- 测量网格（左下，淡出） -->
            <g class="deco-grid" stroke="#ffffff" stroke-opacity="0.07" stroke-width="1">
              <line v-for="x in 9" :key="`gx${x}`" :x1="x * 90 - 40" y1="330" :x2="x * 90 - 40" y2="620" />
              <line v-for="y in 4" :key="`gy${y}`" x1="0" :y1="330 + y * 70" x2="820" :y2="330 + y * 70" />
            </g>
            <!-- 风洞流线（静态，压低至网格区，避开文案） -->
            <g fill="none" stroke="url(#streamFade)" stroke-width="1.2">
              <path d="M-40 400 C 180 372, 420 428, 840 386" />
              <path d="M-40 448 C 200 418, 460 474, 840 432" />
              <path d="M-40 496 C 220 466, 500 520, 840 476" />
              <path d="M-40 544 C 240 514, 540 564, 840 522" />
            </g>
            <!-- 仪表刻度环（右侧，精密仪器意象） -->
            <g class="deco-gauge" transform="translate(640 190)">
              <circle r="118" fill="none" stroke="#ffffff" stroke-opacity="0.14" stroke-width="1.5" />
              <circle r="88" fill="none" stroke="#ffffff" stroke-opacity="0.09" stroke-width="1" />
              <g stroke="#ffffff" stroke-opacity="0.35" stroke-width="2">
                <line
                  v-for="i in 24"
                  :key="`tk${i}`"
                  :x1="0"
                  :y1="-118"
                  :x2="0"
                  :y2="i % 6 === 0 ? -102 : -110"
                  :transform="`rotate(${i * 15})`"
                />
              </g>
              <path
                d="M -83 83 A 118 118 0 0 1 83 83"
                fill="none"
                stroke="var(--bs-color-brand-primary)"
                stroke-opacity="0.9"
                stroke-width="3"
                stroke-linecap="round"
                class="gauge-arc"
              />
              <circle r="5" fill="#ffffff" fill-opacity="0.8" />
            </g>
          </svg>
        </component>
        <div class="brand-scrim" aria-hidden="true" />

        <div class="brand-top">
          <img v-if="logoSrc" :src="logoSrc" :alt="siteName" class="brand-logo" />
          <span class="brand-company">{{ t('auth.login.brandCompany') }}</span>
        </div>

        <div class="brand-center">
          <h1 class="brand-site">{{ siteName }}</h1>
          <div class="brand-rule" />
          <p class="brand-slogan">{{ t('auth.login.brandSlogan') }}</p>
          <p class="brand-tagline">{{ t('auth.login.brandTagline') }}</p>
        </div>

        <div class="brand-bottom" aria-hidden="true">HMVIC DIGITAL PLATFORM</div>
      </aside>

      <!-- 右侧登录区 -->
      <section class="form-zone">
        <div class="brand-strip">
          <img v-if="logoSrc" :src="logoSrc" :alt="siteName" class="brand-strip-logo" />
          <span class="brand-strip-name">{{ t('auth.login.brandCompany') }}</span>
          <span class="brand-strip-site">{{ siteName }}</span>
        </div>

        <div class="login-card">
          <!-- 员工 / 合作方 分段切换（MFA 二步期间锁定在员工侧） -->
          <div v-if="!mfa.active" class="kind-switch" role="tablist">
            <button
              type="button"
              class="kind-btn"
              :class="{ active: kind === 'staff' }"
              role="tab"
              :aria-selected="kind === 'staff'"
              @click="kind = 'staff'"
            >
              {{ t('auth.login.tabStaff') }}
            </button>
            <button
              type="button"
              class="kind-btn"
              :class="{ active: kind === 'partner' }"
              role="tab"
              :aria-selected="kind === 'partner'"
              @click="kind = 'partner'"
            >
              {{ t('auth.login.tabPartner') }}
            </button>
          </div>

          <template v-if="kind === 'staff'">
          <el-tabs v-if="!mfa.active" v-model="activeTab" class="login-tabs">
            <el-tab-pane
              v-if="branding.emailLoginEnabled"
              :label="t('auth.login.emailTab')"
              name="email"
            >
              <el-form class="login-form" @submit.prevent="doEmailLogin">
                <el-form-item class="email-combo-item">
                  <el-input
                    v-model="emailLocal"
                    :placeholder="t('auth.login.emailLocalPlaceholder')"
                    :aria-label="t('auth.login.email')"
                    size="large"
                    inputmode="email"
                    @blur="onEmailLocalBlur"
                    @keyup.enter="sendEmailLoginCode"
                  >
                    <template #append>
                      <el-select
                        v-model="emailDomain"
                        :placeholder="t('auth.login.emailDomainPlaceholder')"
                        :aria-label="t('auth.login.emailDomainPlaceholder')"
                        size="large"
                        class="email-domain-select"
                      >
                        <el-option v-for="d in branding.emailDomains" :key="d" :label="'@' + d" :value="d" />
                      </el-select>
                    </template>
                  </el-input>
                </el-form-item>
                <el-form-item>
                  <div class="mfa-code-row">
                    <el-input
                      v-model="emailForm.code"
                      :placeholder="t('auth.login.emailCodePlaceholder')"
                      :aria-label="t('auth.login.emailCodePlaceholder')"
                      size="large"
                      maxlength="6"
                      inputmode="numeric"
                      class="mfa-code-input"
                      @keyup.enter="doEmailLogin"
                    />
                    <el-button
                      size="large"
                      :loading="emailSending"
                      :disabled="emailCountdown > 0"
                      @click="sendEmailLoginCode"
                    >
                      {{
                        emailCountdown > 0
                          ? t('auth.login.emailResendAfter', { s: emailCountdown })
                          : t('auth.login.sendEmailCode')
                      }}
                    </el-button>
                  </div>
                </el-form-item>
                <el-form-item>
                  <div class="remember-row">
                    <el-checkbox v-model="rememberUser" @change="onRememberUserChange">
                      {{ t('auth.login.rememberUsername') }}
                    </el-checkbox>
                    <el-checkbox v-model="remember" class="remember-box">
                      {{ t('auth.login.remember') }}
                    </el-checkbox>
                  </div>
                </el-form-item>
                <el-alert
                  v-if="emailDebugCode"
                  type="warning"
                  :closable="false"
                  class="mfa-debug"
                  :title="t('auth.login.emailDebugTip', { code: emailDebugCode })"
                />
                <p class="email-tip">{{ t('auth.login.emailTip') }}</p>
                <el-button
                  type="primary"
                  size="large"
                  class="login-btn"
                  :loading="emailLoading"
                  @click="doEmailLogin"
                >
                  {{ t('auth.login.emailSubmit') }}
                </el-button>
              </el-form>
            </el-tab-pane>
            <el-tab-pane :label="t('auth.login.username')" name="account">
              <el-form class="login-form" @submit.prevent="doLogin">
                <el-form-item>
                  <el-input
                    v-model="form.username"
                    :placeholder="t('auth.login.usernamePlaceholder')"
                    :aria-label="t('auth.login.username')"
                    size="large"
                    @keyup.enter="doLogin"
                  />
                </el-form-item>
                <el-form-item>
                  <el-input
                    v-model="form.password"
                    type="password"
                    show-password
                    :placeholder="t('auth.login.passwordPlaceholder')"
                    :aria-label="t('auth.login.password')"
                    size="large"
                    @keyup.enter="doLogin"
                  />
                </el-form-item>
                <el-form-item>
                  <div class="captcha-row">
                    <el-input
                      v-model="form.captchaText"
                      :placeholder="t('auth.login.captchaPlaceholder')"
                      :aria-label="t('auth.login.captchaPlaceholder')"
                      size="large"
                      maxlength="4"
                      class="captcha-input"
                      @keyup.enter="doLogin"
                    />
                    <button
                      type="button"
                      class="captcha-img"
                      :title="t('auth.login.captchaRefresh')"
                      :aria-label="t('auth.login.captchaRefresh')"
                      @click="loadCaptcha"
                    >
                      <img
                        v-if="captchaImgUrl"
                        :src="captchaImgUrl"
                        :alt="t('auth.login.captchaRefresh')"
                        class="captcha-svg"
                      />
                    </button>
                  </div>
                </el-form-item>
                <el-form-item>
                  <div class="remember-row">
                    <el-checkbox v-model="rememberUser" @change="onRememberUserChange">
                      {{ t('auth.login.rememberUsername') }}
                    </el-checkbox>
                    <el-checkbox v-model="remember" class="remember-box">
                      {{ t('auth.login.remember') }}
                    </el-checkbox>
                  </div>
                  <div class="remember-tip">{{ t('auth.login.rememberTip') }}</div>
                </el-form-item>
                <el-button type="primary" size="large" class="login-btn" :loading="loading" @click="doLogin">
                  {{ loading ? t('auth.login.loggingIn') : t('auth.login.submit') }}
                </el-button>
              </el-form>
            </el-tab-pane>
            <el-tab-pane v-if="branding.wecomEnabled" :label="t('auth.login.wecom')" name="wecom">
              <div class="wecom-box">
                <el-button size="large" class="login-btn" :loading="wecomLoading" @click="goWecomQr">
                  {{ wecomLoading ? t('auth.login.wecomRedirecting') : t('auth.login.wecomScan') }}
                </el-button>
                <p class="wecom-tip">{{ t('auth.login.wecomScanTip') }}</p>
              </div>
            </el-tab-pane>
          </el-tabs>

          <!-- MFA 二步验证：密码通过后进入 -->
          <div v-else class="mfa-box">
            <h2 class="mfa-title">{{ t('auth.mfa.title') }}</h2>
            <p class="mfa-tip">{{ t('auth.mfa.tip') }}</p>
            <el-radio-group v-model="mfa.channel" class="mfa-channels">
              <el-radio v-for="c in mfa.channels" :key="c.channel" :value="c.channel">
                {{ c.channel === 'sms' ? t('auth.mfa.channelSms') : t('auth.mfa.channelEmail') }}{{ t('common.format.parenOpen') }}{{ c.target }}{{ t('common.format.parenClose') }}
              </el-radio>
            </el-radio-group>
            <div class="mfa-code-row">
              <el-input
                v-model="mfa.code"
                :placeholder="t('auth.mfa.codePlaceholder')"
                :aria-label="t('auth.mfa.codePlaceholder')"
                size="large"
                maxlength="6"
                class="mfa-code-input"
                @keyup.enter="verifyMfa"
              />
              <el-button
                size="large"
                :loading="mfa.sending"
                :disabled="!mfa.channel || mfa.countdown > 0"
                @click="sendMfaCode"
              >
                {{ mfa.countdown > 0 ? t('auth.mfa.resendAfter', { s: mfa.countdown }) : t('auth.mfa.sendCode') }}
              </el-button>
            </div>
            <el-alert
              v-if="mfa.debugCode"
              type="warning"
              :closable="false"
              class="mfa-debug"
              :title="t('auth.mfa.debugTip', { code: mfa.debugCode })"
            />
            <el-button type="primary" size="large" class="login-btn" :loading="loading" @click="verifyMfa">
              {{ t('auth.mfa.verify') }}
            </el-button>
            <el-button link class="mfa-back" @click="backToPassword">{{ t('auth.mfa.back') }}</el-button>
          </div>

          <div v-if="branding.showDemoAccounts" class="demo-box">
            <div class="demo-title">{{ t('auth.login.demoTitle') }}</div>
            <div class="demo-line">{{ t('auth.login.demoAdmin') }}</div>
            <div class="demo-line">{{ t('auth.login.demoManager') }}</div>
            <div class="demo-line">{{ t('auth.login.demoLeader') }}</div>
          </div>
          </template>

          <!-- 合作方登录（内嵌，独立 token，无图形码/MFA） -->
          <template v-else>
            <p class="partner-tip">{{ t('portal.portal.accountTip') }}</p>
            <el-form class="login-form partner-form" @submit.prevent="doPartnerLogin">
              <el-form-item>
                <el-input
                  v-model="partnerForm.username"
                  :placeholder="t('portal.portal.username')"
                  :aria-label="t('portal.portal.username')"
                  size="large"
                  @keyup.enter="doPartnerLogin"
                />
              </el-form-item>
              <el-form-item>
                <el-input
                  v-model="partnerForm.password"
                  type="password"
                  show-password
                  :placeholder="t('portal.portal.password')"
                  :aria-label="t('portal.portal.password')"
                  size="large"
                  @keyup.enter="doPartnerLogin"
                />
              </el-form-item>
              <el-button type="primary" size="large" class="login-btn" :loading="partnerLoading" @click="doPartnerLogin">
                {{ t('portal.portal.loginBtn') }}
              </el-button>
            </el-form>
            <div class="partner-links">
              <el-button link type="primary" @click="router.push('/portal/register')">
                {{ t('portal.portal.register') }}
              </el-button>
              <el-button link @click="router.push('/portal/tenders')">
                {{ t('portal.portal.browseTenders') }}
              </el-button>
            </div>
          </template>
        </div>

        <div class="form-links">
          <button class="lang-switch" type="button" @click="switchLang">
            {{ theme.locale === 'zh-CN' ? t('common.lang.enUS') : t('common.lang.zhCN') }}
          </button>
          <el-button
            v-if="kind === 'staff'"
            link
            class="portal-entry"
            @click="kind = 'partner'"
          >
            {{ t('auth.login.portalEntry') }}
          </el-button>
          <el-button v-else link class="portal-entry" @click="kind = 'staff'">
            {{ t('portal.portal.internalEntry') }}
          </el-button>
        </div>
      </section>
    </div>

    <footer class="login-footer">
      <span>{{ t('auth.login.footerCopyright', { year }) }}</span>
      <a class="footer-link" href="https://hmvic.cn" target="_blank" rel="noopener noreferrer">
        {{ t('auth.login.footerWebsite') }} · hmvic.cn
      </a>
    </footer>
  </div>
</template>

<style scoped>
.login-page {
  position: fixed;
  inset: 0;
  display: flex;
  flex-direction: column;
  background: var(--bs-color-bg-app);
  overflow: auto;
}

.client-download-entry,
.server-settings-entry {
  position: absolute;
  top: var(--bs-space-4);
  right: var(--bs-space-5);
  z-index: 30;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 32px;
  padding: 4px 12px;
  border: 1px solid var(--bs-color-border-default);
  border-radius: var(--bs-radius-lg);
  background: var(--bs-color-bg-surface);
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-sm);
  text-decoration: none;
  box-shadow: var(--bs-shadow-elevation1);
  cursor: pointer;
  font-family: inherit;
  transition: color var(--bs-motion-base) var(--bs-motion-curve), border-color var(--bs-motion-base) var(--bs-motion-curve);
}

.client-download-entry:hover,
.server-settings-entry:hover {
  color: var(--bs-color-brand-primary);
  border-color: var(--bs-color-brand-primary);
}

.login-main {
  flex: 1;
  display: flex;
  min-height: 0;
}

/* ---- 左侧品牌区（始终深色底，文字用固定浅色；渐变随品牌令牌联动） ---- */
.brand-zone {
  position: relative;
  flex: 0 0 58%;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  padding: var(--bs-space-10) var(--bs-space-10) var(--bs-space-6);
  overflow: hidden;
  color: #ffffff;
  text-shadow: 0 2px 16px rgba(8, 14, 28, 0.55);
  background:
    radial-gradient(
      900px 620px at 88% -12%,
      color-mix(in srgb, var(--bs-color-brand-primary) 55%, transparent),
      transparent 62%
    ),
    linear-gradient(
      152deg,
      color-mix(in srgb, var(--bs-color-brand-primary-active) 55%, #0a1120) 0%,
      #0a1120 52%,
      color-mix(in srgb, var(--bs-color-brand-primary-active) 32%, #0a1120) 100%
    );
}

.brand-deco {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}

/* 文案可读性：压暗品牌区左中部的流光（场景在它下面，文字在它上面） */
.brand-scrim {
  position: absolute;
  inset: 0;
  pointer-events: none;
  background: radial-gradient(
    620px 460px at 34% 46%,
    rgba(8, 14, 28, 0.62) 0%,
    rgba(8, 14, 28, 0.26) 55%,
    transparent 100%
  );
}

/* 仪表读数弧：固定在 -18°（静态；旧版动画的 transform-origin 落在整个 viewBox
   中心导致弧线绕页漂移，已去除全部装饰动效，reduced-motion 下天然静止） */
.gauge-arc {
  transform-box: fill-box;
  transform-origin: center;
  transform: rotate(-18deg);
}

.brand-top {
  position: relative;
  display: flex;
  align-items: center;
  gap: var(--bs-space-3);
}

.brand-logo {
  width: 40px;
  height: 40px;
  object-fit: contain;
}

.brand-company {
  font-size: var(--bs-typography-font-size-lg);
  font-weight: 600;
  letter-spacing: 0.04em;
}

.brand-center {
  position: relative;
  max-width: 520px;
}

.brand-site {
  margin: 0;
  font-size: 40px;
  font-weight: 650;
  letter-spacing: 0.02em;
  line-height: var(--bs-typography-line-height-tight);
}

.brand-rule {
  width: 56px;
  height: 3px;
  margin: var(--bs-space-5) 0;
  border-radius: var(--bs-radius-full);
  background: var(--bs-color-brand-primary);
}

.brand-slogan {
  margin: 0;
  font-size: var(--bs-typography-font-size-lg);
  color: rgba(255, 255, 255, 0.86);
  line-height: var(--bs-typography-line-height-normal);
}

.brand-tagline {
  margin: var(--bs-space-3) 0 0;
  font-size: var(--bs-typography-font-size-sm);
  color: rgba(255, 255, 255, 0.55);
  letter-spacing: 0.06em;
}

.brand-bottom {
  position: relative;
  font-size: var(--bs-typography-font-size-xs);
  letter-spacing: 0.32em;
  color: rgba(255, 255, 255, 0.32);
}

/* ---- 右侧登录区 ---- */
.form-zone {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--bs-space-4);
  padding: var(--bs-space-6) var(--bs-space-4);
}

.brand-strip {
  display: none;
  align-items: center;
  gap: var(--bs-space-2);
  margin-bottom: var(--bs-space-2);
}

.brand-strip-logo {
  width: 28px;
  height: 28px;
  object-fit: contain;
}

.brand-strip-name {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.brand-strip-site {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
}

.login-card {
  width: 400px;
  max-width: 100%;
  padding: var(--bs-space-8);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-lg);
  background: var(--bs-color-bg-surface);
  box-shadow: var(--bs-shadow-elevation3);
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-4);
}

.login-form {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
  margin-top: var(--bs-space-3);
}

.captcha-row {
  display: flex;
  align-items: stretch;
  gap: var(--bs-space-2);
  width: 100%;
}

.captcha-input {
  flex: 1;
}

.captcha-img {
  flex: none;
  width: 132px;
  height: 40px;
  padding: 0;
  border: 1px solid var(--bs-color-border-default);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
  cursor: pointer;
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
}

.captcha-svg {
  display: block;
  width: 100%;
  height: 100%;
}

.mfa-box {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
  margin-top: var(--bs-space-3);
}

.mfa-title {
  margin: 0;
  font-size: var(--bs-typography-font-size-lg);
  color: var(--bs-color-fg-default);
}

.mfa-tip {
  margin: 0;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
}

.remember-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--bs-space-4);
  width: 100%;
}

.remember-row .el-checkbox {
  margin-right: 0;
}

.email-combo-item :deep(.el-input-group__append) {
  padding: 0;
  flex: none;
  width: auto;
}

.email-combo-item :deep(.email-domain-select) {
  width: 140px;
  margin: 0;
  flex: none;
}

.email-combo-item :deep(.email-domain-select .el-select__wrapper) {
  box-shadow: none;
}

.remember-box {
  height: auto;
}

.remember-tip {
  margin: var(--bs-space-1) 0 0;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
  line-height: 1.5;
}

.mfa-channels {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-1);
  align-items: flex-start;
}

.mfa-code-row {
  display: flex;
  gap: var(--bs-space-2);
}

.mfa-code-input {
  flex: 1;
}

.mfa-debug {
  font-size: var(--bs-typography-font-size-xs);
}

.mfa-back {
  align-self: center;
}

.email-tip {
  margin: 0;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
  line-height: 1.6;
}

.login-btn {
  width: 100%;
}

.wecom-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--bs-space-3);
  padding: var(--bs-space-6) 0;
}

.wecom-tip {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.demo-box {
  padding: var(--bs-space-3);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-fill-lighter);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-secondary);
}

.demo-title {
  font-weight: 600;
  margin-bottom: 4px;
  color: var(--bs-color-fg-default);
}

.demo-line {
  line-height: 1.8;
}

.form-links {
  display: flex;
  align-items: center;
  gap: var(--bs-space-4);
}

.lang-switch {
  border: none;
  background: transparent;
  color: var(--bs-color-fg-link);
  cursor: pointer;
  font-size: var(--bs-typography-font-size-sm);
}

.portal-entry {
  color: var(--bs-color-fg-muted);
}

/* ---- 员工/合作方分段切换 ---- */
.kind-switch {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px;
  padding: 4px;
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-fill-lighter);
}

.kind-btn {
  height: 32px;
  border: none;
  border-radius: var(--bs-radius-sm);
  background: transparent;
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-sm);
  cursor: pointer;
}

.kind-btn.active {
  background: var(--bs-color-bg-surface);
  color: var(--bs-color-primary);
  font-weight: 600;
  box-shadow: var(--bs-shadow-elevation1);
}

.partner-tip {
  margin: 0;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.partner-form {
  margin-top: 0;
}

.partner-links {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

/* ---- 页脚 ---- */
.login-footer {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--bs-space-4);
  padding: var(--bs-space-3) var(--bs-space-4);
  border-top: 1px solid var(--bs-color-border-subtle);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.footer-link {
  color: var(--bs-color-fg-muted);
  text-decoration: none;
}

.footer-link:hover {
  color: var(--bs-color-fg-link);
}

/* ---- 键盘焦点可见 ---- */
.lang-switch:focus-visible,
.captcha-img:focus-visible,
.footer-link:focus-visible {
  outline: 2px solid var(--bs-color-brand-primary);
  outline-offset: 2px;
  border-radius: var(--bs-radius-sm);
}

/* ---- 响应式：窄屏品牌区收为顶部横条 ---- */
@media (max-width: 1024px) {
  .brand-zone {
    flex-basis: 50%;
    padding: var(--bs-space-8) var(--bs-space-8) var(--bs-space-5);
  }

  .brand-site {
    font-size: 32px;
  }
}

@media (max-width: 767px) {
  .brand-zone {
    display: none;
  }

  .brand-strip {
    display: flex;
  }

  .form-zone {
    justify-content: flex-start;
    padding-top: var(--bs-space-10);
  }

  .login-card {
    width: 100%;
    box-shadow: var(--bs-shadow-elevation2);
  }

  .client-download-entry,
  .server-settings-entry {
    top: var(--bs-space-3);
    right: var(--bs-space-3);
  }

  .brand-strip {
    margin-top: var(--bs-space-5);
  }

  .captcha-img {
    width: 112px;
  }

  .login-footer {
    flex-direction: column;
    gap: var(--bs-space-1);
  }
}
</style>
