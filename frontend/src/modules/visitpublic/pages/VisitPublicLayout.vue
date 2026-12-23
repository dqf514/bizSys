<script setup lang="ts">
/**
 * 访客自助预约的对外外壳（0.44.0）：微信里直接打开，**免登录、无壳、无标签页**。
 *
 * - 品牌信息走 `getPublicBranding()`（公开实例）—— 刻意不用 `useBrandingStore`，
 *   它内部走内部 `http`（带 token、401 会 refresh / 跳登录），公开页不能碰；
 * - `document.title` 自己维护：`useDocumentTitle` 把 `tabless` 路由排除在外。
 */
import { computed, onMounted, ref, watchEffect } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { getPublicBranding } from '@/api/visitPublic'

defineOptions({ name: 'VisitPublicLayout' })

const { t } = useI18n()
const route = useRoute()

const siteName = ref('')
const logoUrl = ref('')

const brand = computed(() => siteName.value || t('common.app.short'))
const isHome = computed(() => route.path === '/v' || route.path === '/v/')

const pageTitle = computed(() => {
  const key = route.meta?.titleKey as string | undefined
  return key ? t(key) : t('visitor.publicApply.title')
})

onMounted(async () => {
  try {
    const b = await getPublicBranding()
    siteName.value = b.siteName || ''
    logoUrl.value = b.logoUrl || ''
  } catch {
    /* 品牌取不到就用默认站点名，不阻断填表 */
  }
})

// 注册顺序在 App.vue 的 useDocumentTitle 之后 → 同一批依赖变化时本处最后写入，标题以本页为准
watchEffect(() => {
  document.title = `${pageTitle.value} - ${brand.value}`
})
</script>

<template>
  <div class="vp-shell">
    <header class="vp-header">
      <component :is="isHome ? 'div' : 'router-link'" to="/v" class="vp-brand">
        <img v-if="logoUrl" :src="logoUrl" :alt="brand" class="vp-logo" />
        <span class="vp-site">{{ brand }}</span>
      </component>
      <span v-if="!isHome" class="vp-tag">{{ pageTitle }}</span>
    </header>

    <main class="vp-main">
      <router-view />
    </main>

    <footer class="vp-footer">
      <span>© {{ new Date().getFullYear() }} {{ brand }}</span>
    </footer>
  </div>
</template>

<style scoped>
.vp-shell {
  /* 公开页没有后台壳的内部滚动容器，而 reset.css 给 body 设了 overflow:hidden ——
     这里必须自己做滚动容器，否则长表单超出 100vh 的部分直接被裁掉（无法下滑）。
     用 100dvh 兼容移动端地址栏伸缩；flex 子项必须允许撑开（见 .vp-main 的 flex:1 0 auto）。 */
  height: 100vh;
  height: 100dvh;
  overflow-y: auto;
  overscroll-behavior: contain;
  -webkit-overflow-scrolling: touch;
  display: flex;
  flex-direction: column;
  background: var(--bs-color-bg-app);
}

.vp-header {
  position: sticky;
  top: 0;
  z-index: 20;
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  height: var(--bs-layout-topbar-height);
  padding: 0 var(--bs-layout-content-padding);
  background: var(--bs-color-bg-surface);
  border-bottom: 1px solid var(--bs-color-border-subtle);
}

.vp-brand {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  min-width: 0;
  text-decoration: none;
}

.vp-logo {
  max-width: 28px;
  max-height: 28px;
  object-fit: contain;
}

.vp-site {
  font-size: var(--bs-typography-font-size-md);
  font-weight: 600;
  color: var(--bs-color-fg-default);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.vp-tag {
  flex: none;
  margin-left: auto;
  padding: 0 var(--bs-space-2);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-primary);
  border: 1px solid var(--bs-color-primary);
  border-radius: var(--bs-radius-sm);
  white-space: nowrap;
}

.vp-main {
  /* `flex: 1 0 auto`：允许在内容多时撑开而不是被压扁（压扁后溢出部分不可见） */
  flex: 1 0 auto;
  width: 100%;
  max-width: var(--bs-layout-form-max-width);
  margin: 0 auto;
  box-sizing: border-box;
  padding: var(--bs-layout-content-padding);
  padding-bottom: calc(var(--bs-layout-content-padding) + env(safe-area-inset-bottom));
}

.vp-footer {
  flex: none;
  padding: var(--bs-space-4) var(--bs-layout-content-padding);
  text-align: center;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}
</style>
