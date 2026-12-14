<script setup lang="ts">
import { h, resolveComponent } from 'vue'
import { ElMenuItem, ElSubMenu, ElIcon } from 'element-plus'
import { Star, StarFilled } from '@element-plus/icons-vue'
import { useI18n } from 'vue-i18n'
import { useShortcuts } from '@/composables/useShortcuts'
import type { MenuNode } from '@/api/types'

defineOptions({ name: 'SideNavItem' })
const props = defineProps<{ node: MenuNode; collapsed?: boolean }>()

const { t } = useI18n()
const { isFavoritePath, togglePath } = useShortcuts()

function renderIcon(icon?: string) {
  if (!icon) return null
  const comp = resolveComponent(icon)
  if (!comp) return null
  return h(ElIcon, null, { default: () => h(comp as never) })
}

function menuTitle(node: MenuNode) {
  return node.titleKey ? t(node.titleKey) : node.name
}

/** 折叠态用原生 title 悬浮提示菜单名（el-menu-item 的图标-only 模式） */
function tip(node: MenuNode) {
  return props.collapsed ? menuTitle(node) : undefined
}

/** 只有真正的页面（menuType=menu 且有 path）能收藏；目录与无路径节点不给星标 */
function canPin(node: MenuNode) {
  return node.menuType === 'menu' && !!node.path
}

function pinLabel(node: MenuNode) {
  return isFavoritePath(node.path ?? '')
    ? t('common.shortcut.unfavorite')
    : t('common.shortcut.favorite')
}
</script>

<template>
  <ElSubMenu
    v-if="node.menuType === 'dir' && node.children?.length"
    :index="String(node.id)"
    class="nav-sub"
  >
    <template #title>
      <component :is="renderIcon(node.icon)" v-if="node.icon" />
      <span class="nav-label nav-sub-label">{{ menuTitle(node) }}</span>
    </template>
    <SideNavItem v-for="child in node.children" :key="child.id" :node="child" :collapsed="collapsed" />
  </ElSubMenu>
  <ElMenuItem v-else :index="node.path" :title="tip(node)" class="nav-leaf">
    <component :is="renderIcon(node.icon)" v-if="node.icon" />
    <span class="nav-label">{{ menuTitle(node) }}</span>
    <!-- hover 星标：与「我的常用」/ ShortcutBar 同一份收藏夹；@click.stop 不触发菜单跳转 -->
    <button
      v-if="canPin(node)"
      type="button"
      class="nav-pin-btn"
      :class="{ pinned: isFavoritePath(node.path ?? '') }"
      :title="pinLabel(node)"
      :aria-label="pinLabel(node)"
      @click.stop.prevent="togglePath(node.path ?? '')"
    >
      <ElIcon>
        <StarFilled v-if="isFavoritePath(node.path ?? '')" />
        <Star v-else />
      </ElIcon>
    </button>
  </ElMenuItem>
</template>

<style scoped>
:deep(.el-menu-item),
:deep(.el-sub-menu__title) {
  position: relative;
}

/* ---------- 层级：二级目录（次级色 + 加粗）与叶子（常规）拉开 ---------- */
.nav-sub :deep(.el-sub-menu__title) {
  font-size: var(--bs-typography-font-size-sm);
  font-weight: 600;
  color: var(--bs-color-fg-secondary);
}

.nav-sub-label {
  letter-spacing: 0.02em;
}

.nav-leaf {
  font-size: var(--bs-typography-font-size-sm);
}


.nav-pin-btn {
  position: absolute;
  top: 50%;
  right: var(--bs-space-2);
  transform: translateY(-50%);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  padding: 0;
  border: none;
  border-radius: var(--bs-radius-sm);
  background: transparent;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
  cursor: pointer;
  opacity: 0;
}

:deep(.el-menu-item:hover) .nav-pin-btn,
:deep(.el-menu-item:focus-within) .nav-pin-btn,
.nav-pin-btn.pinned,
.nav-pin-btn:focus-visible {
  opacity: 1;
}

.nav-pin-btn:hover {
  color: var(--bs-color-primary);
  background: var(--bs-color-fill-light);
}

.nav-pin-btn.pinned {
  color: var(--bs-color-primary);
}
</style>
