<script setup lang="ts">
import { computed, h, ref, resolveComponent, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElDrawer, ElIcon } from 'element-plus'
import { ArrowRight, ChatDotRound, Star } from '@element-plus/icons-vue'
import { countZoneItems, useNavZones, zoneHasPath } from './useNavZones'
import { useBrandingStore } from '@/stores/branding'
import { useShortcuts } from '@/composables/useShortcuts'
import type { MenuNode } from '@/api/types'

const visible = defineModel<boolean>({ required: true })

const route = useRoute()
const router = useRouter()
const { t } = useI18n()
const branding = useBrandingStore()

const { topMenus, zones, systemZone, menuTitle, toggleZone, isZoneOpen } = useNavZones()

/** 我的常用（0.41.0）：与桌面侧栏 / ShortcutBar 同一份收藏夹 */
const { shortcuts } = useShortcuts()

/** 收藏夹折叠：与桌面侧栏**同一个键**（`bs.navFavCollapsed`，默认折叠），两边状态同步 */
const FAV_COLLAPSED_KEY = 'bs.navFavCollapsed'
const favCollapsed = ref(localStorage.getItem(FAV_COLLAPSED_KEY) !== '0')

function toggleFavorites() {
  favCollapsed.value = !favCollapsed.value
  try {
    localStorage.setItem(FAV_COLLAPSED_KEY, favCollapsed.value ? '1' : '0')
  } catch {
    /* localStorage 不可用时静默降级 */
  }
}

const brandText = computed(() => branding.siteName || t('common.app.short'))

function renderIcon(icon?: string) {
  if (!icon) return null
  const comp = resolveComponent(icon)
  return comp ? h(comp as never) : null
}

function go(node: MenuNode) {
  if (!node.path) return
  visible.value = false
  router.push(node.path)
}

/** 收藏项跳转：与 `go` 同口径（先关抽屉），但收藏夹存的是路径不是菜单节点 */
function goPath(path: string) {
  if (!path) return
  visible.value = false
  router.push(path)
}

function isActivePath(path: string) {
  return route.path === path || route.path.startsWith(`${path}/`)
}

function isActive(node: MenuNode) {
  if (!node.path) return false
  return route.path === node.path || route.path.startsWith(`${node.path}/`)
}

/** 分区头按钮的无障碍描述：分区名 + 展开/收起动作 */
function zoneToggleLabel(zone: MenuNode) {
  const action = isZoneOpen(zone) ? t('common.nav.collapseZone') : t('common.nav.expandZone')
  return `${menuTitle(zone)} - ${action}`
}

/** 用户反馈入口（B13）：与桌面侧栏左下角同一口径 —— 不占菜单，登录即可用 */
const isFeedbackActive = computed(() => route.path.startsWith('/feedback'))

function gotoFeedback() {
  visible.value = false
  if (route.path.startsWith('/feedback')) return
  void router.push('/feedback')
}

/* ---------- 系统管理：分组手风琴（与桌面弹层一致，一次只展开一个） ---------- */

const systemGroups = computed(() =>
  (systemZone.value?.children ?? []).filter((c) => c.visible !== 0 && c.menuType === 'dir'),
)

/** 展开中的分组 id（null = 全部收起） */
const sysOpenGroupId = ref<number | null>(null)

function toggleSystemGroup(id: number) {
  sysOpenGroupId.value = sysOpenGroupId.value === id ? null : id
}

/** 分组下的可见叶子菜单 */
function systemItems(group: MenuNode): MenuNode[] {
  return (group.children ?? []).filter((c) => c.visible !== 0 && c.menuType === 'menu')
}

// 打开抽屉时自动展开当前路由所在分组
watch(visible, (v) => {
  if (!v) return
  const hit = systemGroups.value.find((g) => zoneHasPath(g, route.path))
  if (hit) sysOpenGroupId.value = hit.id
})
</script>

<template>
  <ElDrawer
    v-model="visible"
    direction="ltr"
    size="82%"
    class="mobile-nav-drawer"
    :with-header="false"
  >
    <div class="drawer-brand">
      <img v-if="branding.logoUrl" :src="branding.logoUrl" :alt="brandText" class="brand-logo" />
      <span class="brand-text">{{ brandText }}</span>
    </div>

    <div class="drawer-body">
      <!-- 我的常用：与桌面侧栏同一份收藏夹（prefs.navShortcuts / 角色预设播种） -->
      <div v-if="shortcuts.length" class="nav-group drawer-favorites">
        <button
          type="button"
          class="nav-group-title nav-group-toggle"
          :aria-expanded="!favCollapsed"
          @click="toggleFavorites"
        >
          <ElIcon class="nav-group-caret" :class="{ open: !favCollapsed }"><ArrowRight /></ElIcon>
          <ElIcon><Star /></ElIcon>
          <span class="nav-group-name">{{ t('common.nav.favorites') }}</span>
          <span class="nav-group-count">{{ shortcuts.length }}</span>
        </button>
        <template v-if="!favCollapsed">
          <button
            v-for="fav in shortcuts"
            :key="fav.path"
            type="button"
            class="nav-item nested"
            :class="{ active: isActivePath(fav.path) }"
            @click="goPath(fav.path)"
          >
            <span class="nav-text">{{ fav.title }}</span>
          </button>
        </template>
      </div>

      <button
        v-for="node in topMenus"
        :key="node.id"
        type="button"
        class="nav-item"
        :class="{ active: isActive(node) }"
        @click="go(node)"
      >
        <ElIcon v-if="node.icon"><component :is="renderIcon(node.icon)" /></ElIcon>
        <span class="nav-text">{{ menuTitle(node) }}</span>
      </button>

      <!-- 分区手风琴：与桌面侧栏共用同一展开状态（bs.navZoneOpen） -->
      <div v-for="zone in zones" :key="zone.id" class="nav-group" :class="{ open: isZoneOpen(zone) }">
        <button
          type="button"
          class="nav-group-title nav-group-toggle"
          :aria-expanded="isZoneOpen(zone)"
          :aria-label="zoneToggleLabel(zone)"
          @click="toggleZone(zone)"
        >
          <ElIcon class="nav-group-caret"><ArrowRight /></ElIcon>
          <span class="nav-group-name">{{ menuTitle(zone) }}</span>
          <span class="nav-group-count">{{ countZoneItems(zone) }}</span>
        </button>
        <div v-show="isZoneOpen(zone)" class="nav-group-body">
          <template v-for="child in zone.children" :key="child.id">
            <template v-if="child.menuType === 'dir'">
              <div v-if="child.children?.length" class="nav-sub-title">{{ menuTitle(child) }}</div>
              <button
                v-for="leaf in child.children"
                :key="leaf.id"
                type="button"
                class="nav-item nested"
                :class="{ active: isActive(leaf) }"
                @click="go(leaf)"
              >
                <ElIcon v-if="leaf.icon"><component :is="renderIcon(leaf.icon)" /></ElIcon>
                <span class="nav-text">{{ menuTitle(leaf) }}</span>
              </button>
            </template>
            <button
              v-else
              type="button"
              class="nav-item"
              :class="{ active: isActive(child) }"
              @click="go(child)"
            >
              <ElIcon v-if="child.icon"><component :is="renderIcon(child.icon)" /></ElIcon>
              <span class="nav-text">{{ menuTitle(child) }}</span>
            </button>
          </template>
        </div>
      </div>

      <div v-if="systemZone" class="nav-group system-group">
        <div class="nav-group-title">{{ menuTitle(systemZone) }}</div>
        <div
          v-for="group in systemGroups"
          :key="group.id"
          class="nav-group system-sub-group"
          :class="{ open: sysOpenGroupId === group.id }"
        >
          <button
            type="button"
            class="nav-group-title nav-group-toggle"
            :aria-expanded="sysOpenGroupId === group.id"
            :aria-label="`${menuTitle(group)} - ${sysOpenGroupId === group.id ? t('common.nav.collapseZone') : t('common.nav.expandZone')}`"
            @click="toggleSystemGroup(group.id)"
          >
            <ElIcon class="nav-group-caret"><ArrowRight /></ElIcon>
            <span class="nav-group-name">{{ menuTitle(group) }}</span>
            <span class="nav-group-count">{{ countZoneItems(group) }}</span>
          </button>
          <div v-show="sysOpenGroupId === group.id" class="nav-group-body">
            <button
              v-for="item in systemItems(group)"
              :key="item.id"
              type="button"
              class="nav-item nested"
              :class="{ active: isActive(item) }"
              @click="go(item)"
            >
              <ElIcon v-if="item.icon"><component :is="renderIcon(item.icon)" /></ElIcon>
              <span class="nav-text">{{ menuTitle(item) }}</span>
            </button>
          </div>
        </div>
      </div>

      <!-- 用户反馈：钉在抽屉底部（与桌面左下角一致） -->
      <button
        type="button"
        class="nav-item drawer-feedback"
        :class="{ active: isFeedbackActive }"
        @click="gotoFeedback"
      >
        <ElIcon><ChatDotRound /></ElIcon>
        <span class="nav-text">{{ t('feedback.nav') }}</span>
      </button>
    </div>
  </ElDrawer>
</template>

<style scoped>
.drawer-brand {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  padding: var(--bs-space-3) var(--bs-space-3) var(--bs-space-2);
  border-bottom: 1px solid var(--bs-color-border-subtle);
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.brand-logo {
  max-width: 24px;
  max-height: 24px;
  object-fit: contain;
}

.drawer-body {
  padding: var(--bs-space-2);
  overflow-y: auto;
}

.nav-group {
  margin-top: var(--bs-space-2);
  border-top: 1px solid var(--bs-color-border-subtle);
  padding-top: var(--bs-space-2);
}

.nav-group-title {
  padding: var(--bs-space-1) var(--bs-space-2);
  font-size: var(--bs-typography-font-size-xs);
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--bs-color-fg-muted);
  user-select: none;
}

.nav-group-toggle {
  display: flex;
  align-items: center;
  gap: var(--bs-space-1);
  width: 100%;
  min-height: 44px;
  padding: var(--bs-space-2);
  border: none;
  border-radius: var(--bs-radius-md);
  background: transparent;
  font-size: var(--bs-typography-font-size-xs);
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--bs-color-fg-muted);
  cursor: pointer;
  text-align: left;
}

.nav-group-toggle:hover {
  background: var(--bs-color-fill-hover);
  color: var(--bs-color-fg-default);
}

.nav-group-caret {
  transition: transform var(--bs-motion-fast) var(--bs-motion-curve);
}

.nav-group.open .nav-group-caret {
  transform: rotate(90deg);
}

.nav-group-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.nav-group-count {
  flex: none;
  font-weight: 400;
  letter-spacing: 0;
  opacity: 0.8;
}

.nav-sub-title {
  padding: var(--bs-space-1) var(--bs-space-2) 2px;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
  user-select: none;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  width: 100%;
  min-height: 44px;
  padding: var(--bs-space-2);
  border: none;
  border-radius: var(--bs-radius-md);
  background: transparent;
  color: var(--bs-color-fg-default);
  font-size: var(--bs-typography-font-size-sm);
  cursor: pointer;
  text-align: left;
}

.nav-item.nested {
  padding-left: var(--bs-space-4);
}

.nav-item:hover {
  background: var(--bs-color-fill-hover);
}

.nav-item.active {
  background: var(--bs-color-brand-primary-soft);
  color: var(--bs-color-primary);
  font-weight: 600;
}

.nav-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 用户反馈：钉在抽屉滚动视口底部（与桌面侧栏左下角一致） */
.drawer-feedback {
  position: sticky;
  bottom: 0;
  margin-top: var(--bs-space-2);
  border-top: 1px solid var(--bs-color-border-subtle);
  border-radius: 0;
  background: var(--bs-color-bg-surface);
}

/* 我的常用：抽屉第一段，不要顶部分隔线 */
.drawer-favorites {
  margin-top: 0;
  border-top: none;
  padding-top: 0;
}

.drawer-favorites .nav-group-title {
  display: flex;
  align-items: center;
  gap: var(--bs-space-1);
}

/* 层级：顶级分区色块 + 加粗（与桌面侧栏一致） */
.nav-group-toggle {
  border-radius: var(--bs-radius-sm);
  background: var(--bs-color-fill-light);
  font-weight: 700;
  color: var(--bs-color-fg-default);
}

</style>

<!-- 非 scoped：全局 mobile.css 会把抽屉统一压到近全宽，导航抽屉需要更窄宽度，靠更高优先级覆盖 -->
<style>
@media (max-width: 767px) {
  div.el-drawer.ltr.mobile-nav-drawer {
    width: min(320px, 82vw) !important;
  }
}
</style>
