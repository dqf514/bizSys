<script setup lang="ts">
import { computed, defineAsyncComponent, onMounted, onUnmounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import TopBar from './TopBar.vue'
import SideNav from './SideNav.vue'
import TabWorkspace from './TabWorkspace.vue'
import ContextPanel from './ContextPanel.vue'
import RelatedPanel from './RelatedPanel.vue'
import DangerDeleteDialog from '@/components/common/DangerDeleteDialog.vue'
import { useDangerDelete } from '@/composables/useDangerDelete'
import CommandPalette from './CommandPalette.vue'
import MobileDock from './MobileDock.vue'
import MobileNavDrawer from './MobileNavDrawer.vue'
import DockSettingsDialog from './DockSettingsDialog.vue'
import { useAuthStore } from '@/stores/auth'
import { useThemeStore } from '@/stores/theme'
import { useCommandPalette } from '@/composables/useHotkeys'
import { useIsMobile } from '@/composables/useIsMobile'
import { useDesktopClient } from '@/composables/useDesktopClient'

const AsyncAiAssistant = defineAsyncComponent(() => import('@/components/assistant/AiAssistant.vue'))

const auth = useAuthStore()
const themeStore = useThemeStore()
const router = useRouter()
const { t } = useI18n()
useDesktopClient(router)
const navCollapsed = ref(localStorage.getItem('bs.navCollapsed') === '1')
const { commandVisible } = useCommandPalette()
const danger = useDangerDelete()
const { isMobile } = useIsMobile()

/**
 * 跨标签同步（`storage` 事件只在**其它**标签触发，本标签不会收到自己的写入）。
 *
 * 此前全仓零监听：A 标签登出后 B 标签仍显示已登录 UI，直到下一次请求 401 才被
 * `handleAuthFailure` 整页 `location.href='/login'` —— **B 标签正在填的表单直接丢失**。
 * 主题 / 语言切换也不同步。
 *
 * 这里只做**本地**清理（`auth.clearLocalSession()`，不重发请求：B 标签的 refresh token
 * 已被服务端吊销，再调 logout 只会 401），然后路由内跳登录页，保住 SPA 状态。
 */
const THEME_KEYS = ['bs.theme', 'bs.density', 'bs.accent', 'bs.locale']

function onStorage(e: StorageEvent) {
  if (!e.key) return
  if (e.key === 'bs.access_token') {
    // 被删除（登出）或被替换（另一标签重新登录）
    if (e.newValue === null) {
      auth.clearLocalSession()
      if (!router.currentRoute.value.path.startsWith('/login')) {
        void router.replace({ path: '/login', query: { redirect: router.currentRoute.value.fullPath } })
      }
    }
    return
  }
  if (THEME_KEYS.includes(e.key)) themeStore.syncFromStorage()
}

const aiAssistantReady = ref(false)
let aiIdleTimer: ReturnType<typeof setTimeout> | null = null

onMounted(() => {
  window.addEventListener('storage', onStorage)
  const ric = (window as Window & { requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => number })
    .requestIdleCallback
  if (ric) {
    ric.call(window, () => { aiAssistantReady.value = true }, { timeout: 1500 })
  } else {
    aiIdleTimer = setTimeout(() => { aiAssistantReady.value = true }, 1000)
  }
})
onUnmounted(() => {
  window.removeEventListener('storage', onStorage)
  if (aiIdleTimer) clearTimeout(aiIdleTimer)
})

// 移动端：左侧导航改为抽屉
const navDrawerVisible = ref(false)
watch(isMobile, (v) => {
  if (!v) navDrawerVisible.value = false
})

function toggleNav() {
  navCollapsed.value = !navCollapsed.value
  localStorage.setItem('bs.navCollapsed', navCollapsed.value ? '1' : '0')
}

const gridStyle = computed(() => {
  if (isMobile.value) return { gridTemplateColumns: '1fr' }
  return {
    gridTemplateColumns: navCollapsed.value
      ? 'var(--bs-layout-sidenav-collapsed-width) 1fr auto'
      : 'var(--bs-layout-sidenav-width) 1fr auto',
  }
})
</script>

<template>
  <div class="app-shell" :class="{ mobile: isMobile }">
    <header class="shell-top">
      <TopBar @open-command="commandVisible = true" @open-nav="navDrawerVisible = true" />
    </header>
    <div class="shell-body" :style="gridStyle">
      <aside v-if="!isMobile" class="shell-nav">
        <SideNav :collapsed="navCollapsed" @toggle-nav="toggleNav" />
      </aside>
      <main class="shell-main">
        <TabWorkspace />
      </main>
      <!-- 右侧一列：相关操作（路由感知，可折叠） + 记录详情（页面 publish，可折叠） -->
      <div class="shell-context">
        <RelatedPanel />
        <ContextPanel />
      </div>
    </div>
    <footer v-if="!isMobile" class="shell-status">
      <span class="status-item">{{ auth.user?.name || auth.user?.username || '' }}</span>
      <span class="status-item status-env">{{ t('common.shell.env') }}</span>
      <span class="bs-flex-1" />
      <span class="status-item">{{ t('common.shell.menuCount', { count: auth.menus.length }) }}</span>
    </footer>
    <template v-if="isMobile">
      <MobileNavDrawer v-model="navDrawerVisible" />
      <MobileDock />
      <DockSettingsDialog />
    </template>
    <!-- 全局危险删除确认（0.53.0）：任何入口触发，只弹一次 -->
    <DangerDeleteDialog
      :visible="danger.state.visible"
      :title="danger.state.title"
      :items="danger.state.items"
      :loading="danger.state.loading"
      :deleting="danger.state.deleting"
      :preview-error="danger.state.previewError"
      @update:visible="(v: boolean) => !v && danger.cancel()"
      @confirm="danger.confirm"
    />
    <CommandPalette v-model:visible="commandVisible" />
    <component :is="AsyncAiAssistant" v-if="aiAssistantReady" />
  </div>
</template>

<style scoped>
.app-shell {
  position: fixed;
  inset: 0;
  overflow: hidden;
  display: grid;
  grid-template-rows: var(--bs-layout-topbar-height) 1fr var(--bs-layout-statusbar-height);
  background: var(--bs-color-bg-app);
}

.app-shell.mobile {
  grid-template-rows: var(--bs-layout-topbar-height) 1fr;
}

.shell-top {
  height: var(--bs-layout-topbar-height);
  border-bottom: 1px solid var(--bs-color-border-default);
  background: var(--bs-color-bg-surface);
  overflow: hidden;
}

.shell-body {
  display: grid;
  min-height: 0;
  overflow: hidden;
}

.shell-nav {
  border-right: 1px solid var(--bs-color-border-default);
  background: var(--bs-color-bg-surface);
  overflow: hidden;
  min-width: 0;
}

.shell-main {
  min-width: 0;
  min-height: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.shell-context {
  display: flex;
  min-width: 0;
  height: 100%;
  overflow: hidden;
}

.shell-status {
  height: var(--bs-layout-statusbar-height);
  display: flex;
  align-items: center;
  gap: var(--bs-space-3);
  padding: 0 var(--bs-space-3);
  border-top: 1px solid var(--bs-color-border-default);
  background: var(--bs-color-bg-surface);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.status-env {
  padding: 0 var(--bs-space-2);
  border-radius: var(--bs-radius-full);
  background: var(--bs-color-fill-light);
}
</style>
