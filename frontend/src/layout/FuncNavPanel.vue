<script setup lang="ts">
/**
 * 功能导航面板（0.88.0）：把**全部非系统管理**的导航平铺展示 ——
 * 每个业务分区一列（分区头即列标题，当前路由所在分区标题主色），
 * 分区内二级目录作列内分组小标题、页面作条目；与系统管理 mega menu（0.74.0）同一套视觉。
 *
 * 数据源与侧栏 / 移动抽屉完全同源（`useNavZones` 的 `zones` 已剔除系统管理分区，
 * 且按用户权限过滤）—— 不要在这里另算一份可见性。
 * 工作台是顶级独立菜单（始终钉在侧栏顶部），不属于「分区浏览」范畴，不进本面板。
 */
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { useNavZones, zoneHasPath } from './useNavZones'
import { collectLeaves } from './useNavSearch'
import type { MenuNode } from '@/api/types'

const emit = defineEmits<{ (e: 'navigate'): void }>()

const route = useRoute()
const router = useRouter()
const { t } = useI18n()

const { zones, menuTitle } = useNavZones()

interface PanelEntry {
  key: string
  kind: 'group' | 'item'
  title: string
  node?: MenuNode
}

/** 分区内条目：二级目录作分组小标题，叶子菜单作条目（与折叠态分区浮层同口径） */
function zoneEntries(zone: MenuNode): PanelEntry[] {
  const out: PanelEntry[] = []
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

/** 条目高亮：详情页按路径前缀命中（与侧栏口径一致） */
function isActivePath(node: MenuNode) {
  if (!node.path) return false
  return route.path === node.path || route.path.startsWith(`${node.path}/`)
}

function gotoNode(node: MenuNode | undefined) {
  if (!node?.path) return
  emit('navigate')
  void router.push(node.path)
}
</script>

<template>
  <div class="funcnav-mega" role="menu" :aria-label="t('common.nav.funcNav')">
    <div
      v-for="zone in zones"
      :key="zone.id"
      class="mega-col"
      :class="{ current: zoneHasPath(zone, route.path) }"
    >
      <div class="mega-col-title">{{ menuTitle(zone) }}</div>
      <template v-for="entry in zoneEntries(zone)" :key="entry.key">
        <div v-if="entry.kind === 'group'" class="mega-group-title">{{ entry.title }}</div>
        <button
          v-else
          type="button"
          role="menuitem"
          class="panel-item"
          :class="{ active: entry.node && isActivePath(entry.node) }"
          @click="gotoNode(entry.node)"
        >
          <span>{{ entry.title }}</span>
        </button>
      </template>
    </div>
  </div>
</template>

<style scoped>
/* 与系统管理 mega menu 同一套网格：分组平铺成列、窄屏自动换行 */
.funcnav-mega {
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

/* 当前路由所在分区：标题主色（与系统管理 mega menu 同口径） */
.mega-col.current .mega-col-title {
  color: var(--bs-color-primary);
}

.mega-group-title {
  padding: var(--bs-space-1) var(--bs-space-2) 2px;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
  user-select: none;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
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
</style>
