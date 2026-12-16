<script setup lang="ts">
/**
 * 右侧「相关操作」面板（0.50.0）。
 *
 * **路由感知**：打开哪个页面，面板就给出「从这页出发最可能去哪」——目标标题 / 图标 /
 * 权限全部由菜单树派生（`relatedActions.ts`），无权限的目标自动不出现。
 *
 * - 当前页没有相关操作 → **整个面板不渲染**（宽度 0，不占位、不影响既有布局）；
 * - 可折叠：折叠后只剩一条 28px 的把手，状态落 `localStorage['bs.relatedOpen']`；
 * - 移动端走悬浮按钮 + 抽屉（与 `ContextPanel` 同口径）。
 */
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { Connection, DArrowLeft, DArrowRight } from '@element-plus/icons-vue'
import { ElDrawer } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { useIsMobile } from '@/composables/useIsMobile'
import { resolveRelated } from './relatedActions'
import type { MenuNode } from '@/api/types'

defineOptions({ name: 'RelatedPanel' })

const PANEL_WIDTH = 280
const HANDLE_WIDTH = 28
const OPEN_KEY = 'bs.relatedOpen'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const { t } = useI18n()
const { isMobile } = useIsMobile()

/**
 * FB202612150010 #10④：**默认折叠**（此前默认展开，右侧面板挤压主表格导致核心列截断）。
 * 用户手动展开过（存过 '1'）才默认展开；把手常显，一键展开。
 */
const open = ref(localStorage.getItem(OPEN_KEY) === '1')
const mobileOpen = ref(false)

const groups = computed(() => resolveRelated(route.path, auth.menus))
const hasContent = computed(() => groups.value.length > 0)

const width = computed(() => {
  if (!hasContent.value) return 0
  return open.value ? PANEL_WIDTH : HANDLE_WIDTH
})

function titleOf(node: MenuNode) {
  return node.titleKey ? t(node.titleKey) : node.name
}

function toggle() {
  open.value = !open.value
  try {
    localStorage.setItem(OPEN_KEY, open.value ? '1' : '0')
  } catch {
    /* localStorage 不可用时静默降级 */
  }
}

function goto(node: MenuNode) {
  if (!node.path || route.path === node.path) return
  mobileOpen.value = false
  void router.push(node.path)
}
</script>

<template>
  <aside
    v-if="!isMobile && hasContent"
    class="related-panel"
    :style="{ width: `${width}px` }"
    :class="{ open }"
  >
    <div v-if="open" class="panel-inner">
      <header class="panel-header">
        <div class="panel-title">
          <el-icon><Connection /></el-icon>
          <span>{{ t('common.related.title') }}</span>
        </div>
        <el-tooltip :content="t('common.related.collapse')" placement="left">
          <button class="icon-btn" type="button" :aria-label="t('common.related.collapse')" @click="toggle">
            <el-icon><DArrowRight /></el-icon>
          </button>
        </el-tooltip>
      </header>

      <div class="panel-body">
        <div v-for="group in groups" :key="group.zone.id" class="group">
          <div class="group-title">{{ titleOf(group.zone) }}</div>
          <button
            v-for="item in group.items"
            :key="item.id"
            type="button"
            class="related-item"
            @click="goto(item)"
          >
            <span class="related-item-title">{{ titleOf(item) }}</span>
          </button>
        </div>
      </div>
    </div>

    <el-tooltip v-else :content="t('common.related.expand')" placement="left">
      <button class="reopen-handle" type="button" :aria-label="t('common.related.expand')" @click="toggle">
        <el-icon><DArrowLeft /></el-icon>
      </button>
    </el-tooltip>
  </aside>

  <template v-else-if="isMobile && hasContent">
    <button
      v-if="!mobileOpen"
      class="related-fab"
      type="button"
      :aria-label="t('common.related.expand')"
      @click="mobileOpen = true"
    >
      <el-icon :size="20"><Connection /></el-icon>
    </button>

    <ElDrawer
      v-model="mobileOpen"
      direction="rtl"
      size="88%"
      class="mobile-related-drawer"
      :title="t('common.related.title')"
    >
      <div v-for="group in groups" :key="group.zone.id" class="group">
        <div class="group-title">{{ titleOf(group.zone) }}</div>
        <button
          v-for="item in group.items"
          :key="item.id"
          type="button"
          class="related-item"
          @click="goto(item)"
        >
          <span class="related-item-title">{{ titleOf(item) }}</span>
        </button>
      </div>
    </ElDrawer>
  </template>
</template>

<style scoped>
.related-panel {
  flex-shrink: 0;
  height: 100%;
  overflow: hidden;
  border-left: 1px solid transparent;
  background: var(--bs-color-bg-surface);
  transition: width var(--bs-motion-base) var(--bs-motion-curve);
}

.related-panel.open {
  border-left-color: var(--bs-color-border-default);
}

.panel-inner {
  display: flex;
  flex-direction: column;
  width: 280px;
  height: 100%;
}

.panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
  padding: var(--bs-space-3);
  border-bottom: 1px solid var(--bs-color-border-subtle);
}

.panel-title {
  display: inline-flex;
  align-items: center;
  gap: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-md);
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border: none;
  border-radius: var(--bs-radius-sm);
  background: transparent;
  color: var(--bs-color-fg-muted);
  cursor: pointer;
}

.icon-btn:hover {
  background: var(--bs-color-fill-hover);
  color: var(--bs-color-fg-default);
}

.panel-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: var(--bs-space-2);
}

.group + .group {
  margin-top: var(--bs-space-3);
}

.group-title {
  padding: var(--bs-space-1) var(--bs-space-2);
  font-size: var(--bs-typography-font-size-xs);
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--bs-color-fg-muted);
}

.related-item {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  width: 100%;
  padding: var(--bs-space-2);
  border: none;
  border-radius: var(--bs-radius-sm);
  background: transparent;
  color: var(--bs-color-fg-default);
  font-size: var(--bs-typography-font-size-sm);
  cursor: pointer;
  text-align: left;
}

.related-item:hover {
  background: var(--bs-color-fill-hover);
  color: var(--bs-color-primary);
}

.related-item-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.reopen-handle {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 100%;
  border: none;
  border-left: 1px solid var(--bs-color-border-default);
  background: var(--bs-color-bg-surface);
  color: var(--bs-color-fg-muted);
  cursor: pointer;
}

.reopen-handle:hover {
  color: var(--bs-color-primary);
  background: var(--bs-color-fill-hover);
}

.related-fab {
  position: fixed;
  right: var(--bs-space-2);
  bottom: calc(
    var(--bs-layout-mobile-dock-height) + env(safe-area-inset-bottom) + var(--bs-space-4) + 52px
  );
  z-index: 2049;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  border: none;
  border-radius: var(--bs-radius-full);
  background: var(--bs-color-bg-elevated);
  color: var(--bs-color-primary);
  box-shadow: var(--bs-shadow-elevation3);
  cursor: pointer;
}
</style>

<!-- 非 scoped：覆盖全局 mobile.css 的近全宽抽屉规则，相关操作面板保持较窄宽度 -->
<style>
@media (max-width: 767px) {
  div.el-drawer.rtl.mobile-related-drawer {
    width: min(320px, 86vw) !important;
  }
}
</style>
