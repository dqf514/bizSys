<script setup lang="ts">
import { computed, h, onMounted, onUnmounted, ref, resolveComponent, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElIcon, ElMenu, ElPopover } from 'element-plus'
import { ArrowRight, ChatDotRound, Expand, Fold, Grid, Monitor, Notebook, Search, Setting } from '@element-plus/icons-vue'
import SideNavItem from './SideNavItem.vue'
import NavSortDialog from './NavSortDialog.vue'
import FuncNavPanel from './FuncNavPanel.vue'
import { countZoneItems, useNavZones, zoneHasPath } from './useNavZones'
import { collectLeaves, useNavSearch } from './useNavSearch'
import { usePopoverA11y } from '@/composables/usePopoverA11y'
import { useCommandPalette } from '@/composables/useHotkeys'
import { useBrandingStore, DEFAULT_CLIENT_DOWNLOAD_URL } from '@/stores/branding'
import { getDesktopBridge } from '@/composables/useDesktopClient'
import type { MenuNode } from '@/api/types'

const props = defineProps<{ collapsed: boolean }>()
const emit = defineEmits<{ (e: 'toggle-nav'): void }>()

const route = useRoute()
const router = useRouter()
const { t } = useI18n()
const branding = useBrandingStore()

const isDesktopApp = computed(() => getDesktopBridge() !== null)

function openServerSetup() {
  void getDesktopBridge()?.openServerSetup?.()
}

function openClientDownload() {
  const url = branding.clientDownloadUrl || DEFAULT_CLIENT_DOWNLOAD_URL
  window.open(url, '_blank', 'noopener,noreferrer')
}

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

/* ---------- 功能导航（0.88.0）：替代原「我的常用」 ----------
 * 点击后以系统管理 mega menu 同款方式平铺展示**全部非系统管理**导航（FuncNavPanel）。
 * 收藏夹数据本身保留（菜单项 hover 星标 + 标签栏上方 ShortcutBar 仍是同一份 prefs.navShortcuts），
 * 只是不再在侧栏 / 移动抽屉里占一段列表。 */

const funcNavVisible = ref(false)
const funcNavBtnRef = ref<HTMLButtonElement>()
usePopoverA11y(funcNavVisible, 'nav-funcnav-pop', funcNavBtnRef, { arrowNav: true })

/** mega 宽度：每分区约 205px（6 分区 ≈ 1230 → 封顶 1180）；窄屏由网格自动换行兜底 */
const funcNavWidth = computed(() => Math.min(1180, Math.max(240, zones.value.length * 205)))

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

/** mega menu 宽度：每组约 205px（4 组 ≈ 820px）；窄屏由 popper.js preventOverflow 兜底 */
const megaWidth = computed(() =>
  Math.min(860, Math.max(240, (systemGroups.value.length || 1) * 205)),
)

/** 分组下的可见叶子菜单 */
function systemItems(group: MenuNode): MenuNode[] {
  return (group.children ?? []).filter((c) => c.visible !== 0 && c.menuType === 'menu')
}

/** 分组是否包含当前路由（mega menu 里给当前分组列加主色标题） */
function systemGroupActive(group: MenuNode) {
  return zoneHasPath(group, route.path)
}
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
        <!-- 功能导航（0.88.0）：点击平铺展示全部非系统管理导航（与系统管理 mega menu 同款式） -->
        <div class="nav-funcnav">
          <ElPopover
            v-model:visible="funcNavVisible"
            trigger="click"
            placement="bottom-start"
            :width="funcNavWidth"
            popper-class="nav-funcnav-pop"
            role="menu"
          >
            <template #reference>
              <button
                ref="funcNavBtnRef"
                type="button"
                class="nav-funcnav-btn"
                :title="t('common.nav.funcNav')"
                :aria-label="t('common.nav.funcNav')"
                :aria-expanded="funcNavVisible"
              >
                <ElIcon><Grid /></ElIcon>
                <span class="nav-funcnav-label">{{ t('common.nav.funcNav') }}</span>
              </button>
            </template>
            <FuncNavPanel @navigate="funcNavVisible = false" />
          </ElPopover>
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

      <!-- 功能导航（0.88.0）：折叠态点击打开 mega 面板（与展开态同一组件/同一状态） -->
      <ElPopover
        v-model:visible="funcNavVisible"
        trigger="click"
        placement="right-start"
        :width="funcNavWidth"
        popper-class="nav-funcnav-pop"
        role="menu"
      >
        <template #reference>
          <button
            ref="funcNavBtnRef"
            type="button"
            class="rail-btn"
            :class="{ active: funcNavVisible }"
            :title="t('common.nav.funcNav')"
            :aria-label="t('common.nav.funcNav')"
            :aria-expanded="funcNavVisible"
          >
            <ElIcon><Grid /></ElIcon>
          </button>
        </template>
        <FuncNavPanel @navigate="funcNavVisible = false" />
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

    <!-- 网页版：客户端下载；App 内：服务器设置（隐藏下载入口） -->
    <button
      v-if="!isDesktopApp"
      type="button"
      class="nav-guide-btn nav-client-btn"
      :title="t('common.client.downloadTip')"
      :aria-label="t('common.client.download')"
      @click="openClientDownload"
    >
      <ElIcon><Monitor /></ElIcon>
      <span class="nav-label">{{ t('common.client.download') }}</span>
    </button>

    <button
      v-if="isDesktopApp"
      type="button"
      class="nav-guide-btn nav-server-btn"
      :title="t('common.client.serverSettingsTip')"
      :aria-label="t('common.client.serverSettings')"
      @click="openServerSetup"
    >
      <ElIcon><Setting /></ElIcon>
      <span class="nav-label">{{ t('common.client.serverSettings') }}</span>
    </button>

    <div class="nav-footer">
      <ElPopover
        v-if="systemZone"
        v-model:visible="sysVisible"
        trigger="click"
        :placement="props.collapsed ? 'right-start' : 'top-start'"
        :width="megaWidth"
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

        <!-- Mega menu（0.74.0）：分组平铺成列、全部条目一屏可见（替代一次只展开一组的手风琴） -->
        <div class="system-mega" role="menu" :aria-label="menuTitle(systemZone)">
          <div
            v-for="group in systemGroups"
            :key="group.id"
            class="mega-col"
            :class="{ current: systemGroupActive(group) }"
          >
            <div class="mega-col-title">{{ menuTitle(group) }}</div>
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

/* 功能导航（0.88.0）：固定在搜索框下方、分区列表之上 ——
   一行入口按钮，点击弹 mega 面板（与系统管理 mega menu 同款式） */
.nav-funcnav {
  flex: none;
  padding: 0 var(--bs-space-1) var(--bs-space-1);
  border-bottom: 1px solid var(--bs-color-border-subtle);
}

.nav-funcnav-btn {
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

.nav-funcnav-btn:hover {
  background: var(--bs-color-fill-light);
  color: var(--bs-color-fg-default);
}

.nav-funcnav-label {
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
  border: 1px solid transparent;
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
  border-color: var(--bs-color-border-subtle);
  background: var(--bs-color-brand-primary-soft);
  color: var(--bs-color-brand-primary-hover);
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
  color: var(--bs-color-fg-secondary);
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

/* ---------- 系统管理 mega menu（0.74.0）：分组平铺成列，一屏铺开 ---------- */
.system-mega {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(172px, 1fr));
  gap: var(--bs-space-3) var(--bs-space-4);
  max-height: 68vh;
  overflow-y: auto;
}

.mega-col {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.mega-col-title {
  padding: var(--bs-space-1) var(--bs-space-2);
  font-size: var(--bs-typography-font-size-xs);
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--bs-color-fg-muted);
  user-select: none;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 当前路由所在分组：标题主色（其余分组保持弱色，不喧宾夺主） */
.mega-col.current .mega-col-title {
  color: var(--bs-color-primary);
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
  color: var(--bs-color-brand-primary-hover);
}
</style>
