<script setup lang="ts">
import { computed, h, onMounted, onUnmounted, ref, resolveComponent, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElIcon, ElMenu, ElPopover } from 'element-plus'
import { ArrowRight, ChatDotRound, Expand, Fold, Notebook, Search, Setting, Star } from '@element-plus/icons-vue'
import SideNavItem from './SideNavItem.vue'
import NavSortDialog from './NavSortDialog.vue'
import { countZoneItems, useNavZones, zoneHasPath } from './useNavZones'
import { collectLeaves, useNavSearch } from './useNavSearch'
import { usePopoverA11y } from '@/composables/usePopoverA11y'
import { useCommandPalette } from '@/composables/useHotkeys'
import { useShortcuts } from '@/composables/useShortcuts'
import type { MenuNode } from '@/api/types'

const props = defineProps<{ collapsed: boolean }>()
const emit = defineEmits<{ (e: 'toggle-nav'): void }>()

const route = useRoute()
const router = useRouter()
const { t } = useI18n()

const active = computed(() => route.path)

const {
  topMenus,
  zones,
  systemZone,
  customOrder,
  validOrder,
  navZoneDirs,
  menuTitle,
  persistOrder,
  toggleZone,
  isZoneOpen,
  isZoneActive,
} = useNavZones()

// 失效的个人排序一次性静默重置（避免旧 id 永久卡住默认结构）
const staleResetDone = ref(false)
watch(
  [customOrder, validOrder],
  ([order, valid]) => {
    if (staleResetDone.value || !order.length || valid.length || !navZoneDirs.value.length) return
    staleResetDone.value = true
    void persistOrder('')
  },
  { immediate: true },
)

function renderIcon(icon?: string) {
  if (!icon) return null
  const comp = resolveComponent(icon)
  if (!comp) return null
  return h(ElIcon, null, { default: () => h(comp as never) })
}

/* ---------- 展开态：导航搜索（0.40.0） ---------- */

/**
 * 侧栏此前没有任何搜索框，唯一入口是 Ctrl+K 命令面板 —— 122 个页面靠记忆找。
 * 这里把同一个 `useNavSearch`（拼音 / 别名 / 访问频次排序）接到侧栏顶部，
 * 有输入时把菜单区换成扁平命中列表。**分区手风琴逻辑不动。**
 */
const { keyword, results } = useNavSearch()
const { commandVisible } = useCommandPalette()
const searchInputRef = ref<HTMLInputElement>()
const searching = computed(() => keyword.value.trim().length > 0)

function focusSearch() {
  searchInputRef.value?.focus()
}

/** 折叠态没有输入框：搜索走命令面板（同一个索引与排序） */
function openPalette() {
  commandVisible.value = true
}

function gotoResult(path: string) {
  keyword.value = ''
  void router.push(path)
}

function onSearchKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter') {
    const first = results.value[0]
    if (!first) return
    e.preventDefault()
    gotoResult(first.path)
    return
  }
  if (e.key === 'Escape' && keyword.value) {
    e.preventDefault()
    keyword.value = ''
  }
}

/** `/` 聚焦搜索框（折叠态没有输入框 → 开命令面板）；正在输入时不抢键 */
function onGlobalKeydown(e: KeyboardEvent) {
  if (e.key !== '/' || e.ctrlKey || e.metaKey || e.altKey) return
  const target = e.target as HTMLElement | null
  if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)) {
    return
  }
  e.preventDefault()
  if (props.collapsed) commandVisible.value = true
  else focusSearch()
}

onMounted(() => window.addEventListener('keydown', onGlobalKeydown))
onUnmounted(() => window.removeEventListener('keydown', onGlobalKeydown))

/* ---------- 我的常用（0.41.0）：与标签栏上方 ShortcutBar 共用 prefs.navShortcuts ---------- */

/**
 * 收藏夹只此一份数据（`useShortcuts`），侧栏这里只是把同一批条目再渲染一遍 ——
 * 用户从未自定义过时由 `/auth/me` 的角色预设播种（见 `useShortcuts::seedFromPreset`）。
 */
const { shortcuts, reorder } = useShortcuts()

/** 收藏夹拖动排序（与标签栏 ShortcutBar 同一份数据、同一套拖拽口径） */
const favDragIndex = ref(-1)

function onFavDragStart(index: number) {
  favDragIndex.value = index
}

function onFavDrop(index: number) {
  if (favDragIndex.value >= 0 && favDragIndex.value !== index) {
    reorder(favDragIndex.value, index)
  }
  favDragIndex.value = -1
}

/**
 * 收藏夹折叠开关（手动、与分区手风琴**互不排斥**）。
 *
 * 收藏夹最长 20 条，展开时最多占侧栏 30vh —— 默认**折叠**，只留一行标题，
 * 用户点开才渲染列表。状态只落本地（`bs.navFavCollapsed`），不进用户 prefs。
 */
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

function gotoFavorite(path: string) {
  if (route.path !== path) void router.push(path)
}

/** 收藏项高亮：详情页按路径前缀命中 */
function isFavoriteActive(path: string) {
  return route.path === path || route.path.startsWith(`${path}/`)
}

/** 折叠态：收藏夹走浮层（与分区浮层同一套样式） */
const favVisible = ref(false)

/* ---------- 展开态：分区手风琴 ---------- */

/** 分区头按钮的无障碍描述：分区名 + 展开/收起动作 */
function zoneToggleLabel(zone: MenuNode) {
  const action = isZoneOpen(zone) ? t('common.nav.collapseZone') : t('common.nav.expandZone')
  return `${menuTitle(zone)} - ${action}`
}

/* ---------- 折叠态：图标轨 + 浮层 ---------- */

interface FlyoutEntry {
  key: string
  kind: 'group' | 'item'
  title: string
  node?: MenuNode
}

/** 浮层条目：二级目录作为分组标题，叶子菜单作为条目 */
function flyoutEntries(zone: MenuNode): FlyoutEntry[] {
  const out: FlyoutEntry[] = []
  for (const child of zone.children ?? []) {
    if (child.visible === 0) continue
    if (child.menuType === 'dir') {
      const leaves = collectLeaves(child)
      if (!leaves.length) continue
      out.push({ key: `g-${child.id}`, kind: 'group', title: menuTitle(child) })
      for (const leaf of leaves) {
        out.push({ key: `i-${leaf.id}`, kind: 'item', title: menuTitle(leaf), node: leaf })
      }
    } else if (child.menuType === 'menu') {
      out.push({ key: `i-${child.id}`, kind: 'item', title: menuTitle(child), node: child })
    }
  }
  return out
}

/** 当前打开的浮层分区（一次只开一个） */
const flyoutZoneId = ref<number | null>(null)

function onFlyoutVisible(zone: MenuNode, v: boolean) {
  if (v) flyoutZoneId.value = zone.id
  else if (flyoutZoneId.value === zone.id) flyoutZoneId.value = null
}

function openFlyout(zone: MenuNode) {
  if (flyoutZoneId.value !== zone.id) flyoutZoneId.value = zone.id
}

function closeFlyout() {
  flyoutZoneId.value = null
}

function gotoNode(node: MenuNode) {
  if (!node.path) return
  closeFlyout()
  router.push(node.path)
}

/* ---------- 底部工具栏：系统管理入口（向上弹层） + 折叠切换 ---------- */

/**
 * 用户反馈入口（B13）：固定在导航左下角，**不占菜单** —— 菜单行 `Feedback` 在种子里是隐藏的
 * （只承载 4 个权限点），所以路由走 `extraRoutes`，这里硬编码入口，全员可点（仅需登录）。
 */
const isFeedbackActive = computed(() => route.path.startsWith('/feedback'))

function gotoFeedback() {
  if (route.path.startsWith('/feedback')) return
  void router.push('/feedback')
}

const isGuideActive = computed(() => route.path.startsWith('/guide'))

function gotoGuide() {
  if (route.path.startsWith('/guide')) return
  void router.push('/guide')
}

const sysVisible = ref(false)
const sysBtnRef = ref<HTMLButtonElement>()
usePopoverA11y(sysVisible, 'nav-system-pop', sysBtnRef, { arrowNav: true })

function gotoSystemItem(node: MenuNode) {
  if (!node.path) return
  sysVisible.value = false
  router.push(node.path)
}

/** 弹层内当前路由高亮（详情页按路径前缀命中） */
function isActivePath(node: MenuNode) {
  if (!node.path) return false
  return route.path === node.path || route.path.startsWith(`${node.path}/`)
}

/* ---------- 系统管理弹层：分组手风琴（与主导航分区一致，一次只展开一个） ---------- */

/** 系统管理下的可见分组（目录） */
const systemGroups = computed(() =>
  (systemZone.value?.children ?? []).filter((c) => c.visible !== 0 && c.menuType === 'dir'),
)

/** 展开中的分组 id（null = 全部收起） */
const sysOpenGroupId = ref<number | null>(null)

/** 点击分组头：展开该分组并收起先前展开的；再点已展开的则整体收起 */
function toggleSystemGroup(id: number) {
  sysOpenGroupId.value = sysOpenGroupId.value === id ? null : id
}

/** 分组下的可见叶子菜单 */
function systemItems(group: MenuNode): MenuNode[] {
  return (group.children ?? []).filter((c) => c.visible !== 0 && c.menuType === 'menu')
}

/** 分组是否包含当前路由（用于打开弹层时定位） */
function systemGroupActive(group: MenuNode) {
  return zoneHasPath(group, route.path)
}

// 打开弹层时自动展开当前路由所在分组（没有则保持上次状态）
watch(sysVisible, (v) => {
  if (!v) return
  const hit = systemGroups.value.find((g) => systemGroupActive(g))
  if (hit) sysOpenGroupId.value = hit.id
})
</script>

<template>
  <div class="side-nav" :class="{ collapsed: props.collapsed }">
    <!-- 展开态：搜索框 +（命中时）扁平结果 /（平时）工作台 + 分区手风琴 -->
    <template v-if="!props.collapsed">
      <div class="nav-search">
        <ElIcon class="nav-search-icon"><Search /></ElIcon>
        <input
          ref="searchInputRef"
          v-model="keyword"
          type="text"
          enterkeyhint="search"
          class="nav-search-input"
          :placeholder="t('common.nav.searchPlaceholder')"
          :aria-label="t('common.nav.search')"
          @keydown="onSearchKeydown"
        />
      </div>

      <div v-if="searching" class="nav-results" role="listbox" :aria-label="t('common.nav.search')">
        <button
          v-for="item in results"
          :key="item.id"
          type="button"
          role="option"
          class="zone-item nav-result-item"
          @click="gotoResult(item.path)"
        >
          <span class="nav-result-title">{{ item.title }}</span>
          <span v-if="item.zone" class="nav-result-zone">{{ item.zone }}</span>
        </button>
        <div v-if="!results.length" class="nav-empty">{{ t('common.nav.noResult') }}</div>
      </div>

      <template v-else>
        <!-- 我的常用：与 ShortcutBar 同一份收藏夹，hover 菜单项的星标可增删 -->
        <div v-if="shortcuts.length" class="nav-favorites" :class="{ collapsed: favCollapsed }">
          <button
            type="button"
            class="nav-favorites-title"
            :aria-expanded="!favCollapsed"
            :aria-label="`${t('common.nav.favorites')} - ${favCollapsed ? t('common.nav.expandZone') : t('common.nav.collapseZone')}`"
            @click="toggleFavorites"
          >
            <ElIcon class="nav-fav-caret"><ArrowRight /></ElIcon>
            <ElIcon><Star /></ElIcon>
            <span class="nav-fav-label">{{ t('common.nav.favorites') }}</span>
            <span class="nav-fav-count">{{ shortcuts.length }}</span>
          </button>
          <div v-show="!favCollapsed" class="nav-favorites-body">
            <button
              v-for="(fav, favIndex) in shortcuts"
              :key="fav.path"
              type="button"
              class="zone-item nav-fav-item"
              :class="{ active: isFavoriteActive(fav.path), dragging: favDragIndex === favIndex }"
              draggable="true"
              @click="gotoFavorite(fav.path)"
              @dragstart="onFavDragStart(favIndex)"
              @dragover.prevent
              @drop="onFavDrop(favIndex)"
              @dragend="favDragIndex = -1"
            >
              <span class="nav-fav-title">{{ fav.title }}</span>
            </button>
          </div>
        </div>

        <ElMenu :default-active="active" class="nav-menu" router>
          <SideNavItem v-for="node in topMenus" :key="node.id" :node="node" />
          <div
            v-for="zone in zones"
            :key="zone.id"
            class="nav-zone"
            :class="{ open: isZoneOpen(zone), active: isZoneActive(zone) }"
          >
            <button
              type="button"
              class="nav-zone-title"
              :aria-expanded="isZoneOpen(zone)"
              :aria-label="zoneToggleLabel(zone)"
              @click="toggleZone(zone)"
            >
              <ElIcon class="nav-zone-caret"><ArrowRight /></ElIcon>
              <component :is="renderIcon(zone.icon)" v-if="zone.icon" class="nav-zone-icon" />
              <span class="nav-zone-name">{{ menuTitle(zone) }}</span>
              <span class="nav-zone-count">{{ countZoneItems(zone) }}</span>
            </button>
            <div v-show="isZoneOpen(zone)" class="nav-zone-body">
              <SideNavItem v-for="child in zone.children" :key="child.id" :node="child" />
            </div>
          </div>
        </ElMenu>
      </template>
    </template>

    <!-- 折叠态：图标轨（搜索 + 工作台 + 各分区），悬停/聚焦弹出分区浮层 -->
    <div v-else class="nav-rail">
      <button
        type="button"
        class="rail-btn"
        :title="t('common.nav.search')"
        :aria-label="t('common.nav.search')"
        @click="openPalette"
      >
        <ElIcon><Search /></ElIcon>
      </button>

      <button
        v-for="node in topMenus"
        :key="node.id"
        type="button"
        class="rail-btn"
        :class="{ active: isActivePath(node) }"
        :title="menuTitle(node)"
        :aria-label="menuTitle(node)"
        @click="gotoNode(node)"
      >
        <component :is="renderIcon(node.icon)" v-if="node.icon" />
      </button>

      <!-- 我的常用（折叠态走浮层，与分区浮层同一套样式） -->
      <ElPopover
        v-if="shortcuts.length"
        v-model:visible="favVisible"
        trigger="hover"
        placement="right-start"
        :width="220"
        popper-class="nav-zone-flyout"
      >
        <template #reference>
          <button
            type="button"
            class="rail-btn"
            :class="{ active: favVisible }"
            :title="t('common.nav.favorites')"
            :aria-label="t('common.nav.favorites')"
            :aria-expanded="favVisible"
          >
            <ElIcon><Star /></ElIcon>
          </button>
        </template>

        <div class="zone-panel" role="menu" :aria-label="t('common.nav.favorites')">
          <div class="zone-panel-title">{{ t('common.nav.favorites') }}</div>
          <button
            v-for="fav in shortcuts"
            :key="fav.path"
            type="button"
            role="menuitem"
            class="zone-item"
            :class="{ active: isFavoriteActive(fav.path) }"
            @click="favVisible = false; gotoFavorite(fav.path)"
          >
            <span>{{ fav.title }}</span>
          </button>
        </div>
      </ElPopover>

      <ElPopover
        v-for="zone in zones"
        :key="zone.id"
        :visible="flyoutZoneId === zone.id"
        trigger="hover"
        placement="right-start"
        :width="260"
        popper-class="nav-zone-flyout"
        @update:visible="(v: boolean) => onFlyoutVisible(zone, v)"
      >
        <template #reference>
          <button
            type="button"
            class="rail-btn"
            :class="{ active: isZoneActive(zone) }"
            :title="menuTitle(zone)"
            :aria-label="menuTitle(zone)"
            :aria-expanded="flyoutZoneId === zone.id"
            @click="openFlyout(zone)"
            @keydown.esc="closeFlyout()"
          >
            <component :is="renderIcon(zone.icon)" v-if="zone.icon" />
          </button>
        </template>

        <div class="zone-panel" role="menu" :aria-label="menuTitle(zone)">
          <div class="zone-panel-title">{{ menuTitle(zone) }}</div>
          <template v-for="entry in flyoutEntries(zone)" :key="entry.key">
            <div v-if="entry.kind === 'group'" class="zone-group-title">{{ entry.title }}</div>
            <button
              v-else
              type="button"
              role="menuitem"
              class="zone-item"
              :class="{ active: entry.node && isActivePath(entry.node) }"
              @click="entry.node && gotoNode(entry.node)"
            >
              <span>{{ entry.title }}</span>
            </button>
          </template>
        </div>
      </ElPopover>
    </div>

    <!-- 用户反馈入口：固定在导航左下角（系统管理工具条之上） -->
    <button
      type="button"
      class="nav-feedback-btn"
      :class="{ active: isFeedbackActive }"
      :title="t('feedback.nav')"
      :aria-label="t('feedback.nav')"
      @click="gotoFeedback"
    >
      <ElIcon><ChatDotRound /></ElIcon>
      <span class="nav-label">{{ t('feedback.nav') }}</span>
    </button>

    <!-- 系统指南入口：固定在导航左下角（反馈入口下方），不占菜单 -->
    <button
      type="button"
      class="nav-guide-btn"
      :class="{ active: isGuideActive }"
      :title="t('common.nav.guide')"
      :aria-label="t('common.nav.guide')"
      @click="gotoGuide"
    >
      <ElIcon><Notebook /></ElIcon>
      <span class="nav-label">{{ t('common.nav.guide') }}</span>
    </button>

    <div class="nav-footer">
      <ElPopover
        v-if="systemZone"
        v-model:visible="sysVisible"
        trigger="click"
        :placement="props.collapsed ? 'right-start' : 'top-start'"
        :width="300"
        popper-class="nav-system-pop"
        role="menu"
      >
        <template #reference>
          <button
            ref="sysBtnRef"
            type="button"
            class="nav-system-btn"
            :title="menuTitle(systemZone)"
            :aria-label="menuTitle(systemZone)"
          >
            <ElIcon><Setting /></ElIcon>
            <span class="nav-label">{{ menuTitle(systemZone) }}</span>
          </button>
        </template>

        <div class="system-panel" role="menu" :aria-label="menuTitle(systemZone)">
          <div
            v-for="group in systemGroups"
            :key="group.id"
            class="system-group"
            :class="{ open: sysOpenGroupId === group.id }"
          >
            <button
              type="button"
              class="system-group-title"
              :aria-expanded="sysOpenGroupId === group.id"
              :aria-label="`${menuTitle(group)} - ${sysOpenGroupId === group.id ? t('common.nav.collapseZone') : t('common.nav.expandZone')}`"
              @click="toggleSystemGroup(group.id)"
            >
              <ElIcon class="system-group-caret"><ArrowRight /></ElIcon>
              <span class="system-group-name">{{ menuTitle(group) }}</span>
              <span class="system-group-count">{{ countZoneItems(group) }}</span>
            </button>
            <div v-show="sysOpenGroupId === group.id" class="system-group-body">
              <button
                v-for="item in systemItems(group)"
                :key="item.id"
                type="button"
                role="menuitem"
                class="panel-item"
                :class="{ active: isActivePath(item) }"
                @click="gotoSystemItem(item)"
              >
                <span>{{ menuTitle(item) }}</span>
              </button>
            </div>
          </div>
        </div>
      </ElPopover>

      <button
        type="button"
        class="nav-fold-btn"
        :title="props.collapsed ? t('common.action.expand') : t('common.action.collapse')"
        :aria-label="props.collapsed ? t('common.action.expand') : t('common.action.collapse')"
        @click="emit('toggle-nav')"
      >
        <ElIcon>
          <Expand v-if="props.collapsed" />
          <Fold v-else />
        </ElIcon>
      </button>
    </div>

    <NavSortDialog />
  </div>
</template>

<style scoped>
.side-nav {
  height: 100%;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.nav-menu {
  border-right: none;
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  background: transparent;
}

/* 展开态顶部搜索框 */
.nav-search {
  flex: none;
  display: flex;
  align-items: center;
  gap: var(--bs-space-1);
  padding: var(--bs-space-2) var(--bs-space-2) var(--bs-space-1);
}

.nav-search-icon {
  flex: none;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
}

.nav-search-input {
  flex: 1;
  min-width: 0;
  height: var(--bs-density-nav-item-height);
  padding: 0 var(--bs-space-2);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
  color: var(--bs-color-fg-default);
  font-size: var(--bs-typography-font-size-sm);
  outline: none;
}

.nav-search-input:focus {
  border-color: var(--bs-color-primary);
}

.nav-search-input::placeholder {
  color: var(--bs-color-fg-muted);
}

/* 命中列表：有输入时替换菜单区（同一套滚动模型，表格/菜单内部滚动） */
.nav-results {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 0 var(--bs-space-1) var(--bs-space-2);
}

.nav-result-item {
  justify-content: space-between;
}

.nav-result-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.nav-result-zone {
  flex: none;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.nav-empty {
  padding: var(--bs-space-3) var(--bs-space-2);
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-muted);
}

/* 我的常用：固定在搜索框下方、分区列表之上。
   **默认折叠**（只留一行标题）；展开时列表自身滚动，最多占 30vh。 */
.nav-favorites {
  flex: none;
  padding: 0 var(--bs-space-1) var(--bs-space-1);
  border-bottom: 1px solid var(--bs-color-border-subtle);
}

.nav-favorites-body {
  max-height: 30vh;
  overflow-y: auto;
}

.nav-favorites-title {
  display: flex;
  align-items: center;
  gap: var(--bs-space-1);
  width: 100%;
  padding: var(--bs-space-1) var(--bs-space-2);
  border: none;
  border-radius: var(--bs-radius-sm);
  background: transparent;
  font-size: var(--bs-typography-font-size-xs);
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--bs-color-fg-muted);
  cursor: pointer;
  text-align: left;
  user-select: none;
}

.nav-favorites-title:hover {
  background: var(--bs-color-fill-light);
  color: var(--bs-color-fg-default);
}

.nav-fav-caret {
  transition: transform var(--bs-motion-fast) var(--bs-motion-curve);
}

.nav-favorites:not(.collapsed) .nav-fav-caret {
  transform: rotate(90deg);
}

.nav-fav-label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.nav-fav-count {
  flex: none;
  font-weight: 400;
  letter-spacing: 0;
  opacity: 0.8;
}

/* 两条类名压过 `.zone-item` 的默认内边距（单类名同权重、靠后定义会赢） */
.nav-favorites .nav-fav-item {
  padding: var(--bs-space-1) var(--bs-space-2);
}

.nav-fav-item.dragging {
  opacity: 0.5;
}

.nav-fav-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* ---------- 层级：顶级分区（色块 + 大一号 + 加粗） / 下级（缩进 + 引导线） ---------- */
.nav-zone {
  margin-top: var(--bs-space-2);
}

.nav-zone-title {
  display: flex;
  align-items: center;
  gap: var(--bs-space-1);
  width: 100%;
  padding: var(--bs-space-1) var(--bs-space-2);
  border: none;
  border-left: 3px solid transparent;
  border-radius: var(--bs-radius-sm);
  background: var(--bs-color-fill-light);
  font-size: var(--bs-typography-font-size-sm);
  font-weight: 700;
  color: var(--bs-color-fg-default);
  cursor: pointer;
  text-align: left;
}

.nav-zone-title:hover {
  background: var(--bs-color-fill-hover);
}

.nav-zone.active > .nav-zone-title {
  border-left-color: var(--bs-color-primary);
  background: var(--bs-color-brand-primary-soft);
  color: var(--bs-color-primary);
}

.nav-zone-icon {
  flex: none;
  font-size: var(--bs-typography-font-size-sm);
}

/* 下级：整体右移 + 左侧细引导线，和顶级色块拉开层次 */
.nav-zone-body {
  margin: var(--bs-space-1) 0 0 var(--bs-space-2);
  padding-left: var(--bs-space-2);
  border-left: 1px solid var(--bs-color-border-subtle);
}

.nav-zone-caret {
  transition: transform var(--bs-motion-fast) var(--bs-motion-curve);
}

.nav-zone.open .nav-zone-caret {
  transform: rotate(90deg);
}

.nav-zone-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.nav-zone-count {
  flex: none;
  font-weight: 400;
  letter-spacing: 0;
  color: var(--bs-color-fg-muted);
  opacity: 0.8;
}

/* 折叠态：全导航零文字（底部入口文字隐藏，仅留图标） */
.side-nav.collapsed .nav-label,
.side-nav.collapsed :deep(.nav-label) {
  display: none;
}

/* 折叠态图标轨 */
.nav-rail {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--bs-space-1);
  padding: var(--bs-space-2) 0;
}

.rail-btn {
  flex: none;
  width: 40px;
  height: 40px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: none;
  border-radius: var(--bs-radius-md);
  background: transparent;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-lg);
  cursor: pointer;
}

.rail-btn:hover {
  background: var(--bs-color-fill-light);
  color: var(--bs-color-primary);
}

.rail-btn.active {
  background: var(--bs-color-brand-primary-soft);
  color: var(--bs-color-primary);
}

/* 分区浮层面板 */
.zone-panel {
  display: flex;
  flex-direction: column;
  max-height: 70vh;
  overflow-y: auto;
}

.zone-panel-title {
  padding: var(--bs-space-1) var(--bs-space-2);
  font-size: var(--bs-typography-font-size-xs);
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--bs-color-fg-muted);
  user-select: none;
}

.zone-group-title {
  padding: var(--bs-space-1) var(--bs-space-2) 2px;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
  user-select: none;
}

.zone-item {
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

.zone-item:hover {
  background: var(--bs-color-fill-hover);
}

.zone-item.active {
  color: var(--bs-color-primary);
  background: var(--bs-color-brand-primary-soft);
}

.nav-feedback-btn {
  flex: none;
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  height: var(--bs-density-nav-item-height);
  /* 与 .nav-footer 内按钮的左边缘对齐（footer 自带 --bs-space-1 内边距） */
  padding: 0 var(--bs-space-3);
  border: none;
  border-top: 1px solid var(--bs-color-border-default);
  background: transparent;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
  cursor: pointer;
}

.side-nav.collapsed .nav-feedback-btn,
.side-nav.collapsed .nav-guide-btn {
  justify-content: center;
  padding: 0;
}

.nav-guide-btn {
  flex: none;
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  height: var(--bs-density-nav-item-height);
  padding: 0 var(--bs-space-3);
  border: none;
  background: transparent;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
  cursor: pointer;
}

.nav-guide-btn:hover {
  background: var(--bs-color-fill-light);
  color: var(--bs-color-primary);
}

.nav-guide-btn.active {
  background: var(--bs-color-brand-primary-soft);
  color: var(--bs-color-primary);
}

.nav-feedback-btn:hover {
  background: var(--bs-color-fill-light);
  color: var(--bs-color-primary);
}

.nav-feedback-btn.active {
  background: var(--bs-color-brand-primary-soft);
  color: var(--bs-color-primary);
}

.nav-footer {
  flex: none;
  display: flex;
  align-items: center;
  gap: var(--bs-space-1);
  border-top: 1px solid var(--bs-color-border-default);
  padding: var(--bs-space-1);
}

.nav-system-btn {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: 6px;
  height: var(--bs-density-nav-item-height);
  padding: 0 var(--bs-space-2);
  border: none;
  border-radius: var(--bs-radius-md);
  background: transparent;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
  cursor: pointer;
}

.side-nav.collapsed .nav-system-btn {
  justify-content: center;
  padding: 0;
}

.nav-system-btn:hover {
  background: var(--bs-color-fill-light);
  color: var(--bs-color-primary);
}

.nav-fold-btn {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: var(--bs-density-nav-item-height);
  border: none;
  border-radius: var(--bs-radius-md);
  background: transparent;
  color: var(--bs-color-fg-muted);
  cursor: pointer;
}

.nav-fold-btn:hover {
  background: var(--bs-color-fill-light);
  color: var(--bs-color-primary);
}

.system-panel {
  display: flex;
  flex-direction: column;
  max-height: 60vh;
  overflow-y: auto;
}

.system-group + .system-group {
  margin-top: var(--bs-space-1);
  padding-top: var(--bs-space-1);
  border-top: 1px solid var(--bs-color-border-subtle);
}

.system-group-title {
  display: flex;
  align-items: center;
  gap: var(--bs-space-1);
  width: 100%;
  padding: var(--bs-space-1) var(--bs-space-2);
  border: none;
  border-radius: var(--bs-radius-sm);
  background: transparent;
  font-size: var(--bs-typography-font-size-xs);
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--bs-color-fg-muted);
  cursor: pointer;
  text-align: left;
  user-select: none;
}

.system-group-title:hover {
  background: var(--bs-color-fill-light);
  color: var(--bs-color-fg-default);
}

.system-group-caret {
  transition: transform var(--bs-motion-fast) var(--bs-motion-curve);
}

.system-group.open .system-group-caret {
  transform: rotate(90deg);
}

.system-group-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.system-group-count {
  flex: none;
  font-weight: 400;
  letter-spacing: 0;
  color: var(--bs-color-fg-muted);
  opacity: 0.8;
}

.panel-item {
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

.panel-item:hover {
  background: var(--bs-color-fill-hover);
}

.panel-item.active {
  color: var(--bs-color-primary);
  background: var(--bs-color-brand-primary-soft);
}

:deep(.el-menu-item),
:deep(.el-sub-menu__title) {
  height: var(--bs-density-nav-item-height);
  line-height: var(--bs-density-nav-item-height);
}

:deep(.el-menu-item.is-active) {
  background: var(--bs-color-brand-primary-soft);
  color: var(--bs-color-primary);
}
</style>
