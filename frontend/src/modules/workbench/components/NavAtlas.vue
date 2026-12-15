<script setup lang="ts">
/**
 * 全站导航总览（0.50.0）：一页看到**所有域 + 子导航**的全部链接。
 *
 * - 数据源就是菜单树（`useNavZones`），因此天然按当前用户权限过滤，也天然跟随菜单改版；
 * - 不做折叠、不做分页 —— 目的就是「一眼看全」，检索走侧栏搜索 / Ctrl+K；
 * - 顶级分区 → 二级目录 → 叶子三层，分区用色块标题、目录用小标题、叶子里联排布。
 */
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import WidgetShell from './WidgetShell.vue'
import { countZoneItems, useNavZones } from '@/layout/useNavZones'
import type { MenuNode } from '@/api/types'

defineOptions({ name: 'NavAtlas' })

const { t } = useI18n()
const router = useRouter()
const { zones, systemZone, menuTitle } = useNavZones()

interface AtlasGroup {
  key: string
  /** 二级目录名；直接挂在分区下的叶子为空串 */
  title: string
  items: MenuNode[]
}

function groupsOf(zone: MenuNode): AtlasGroup[] {
  const groups: AtlasGroup[] = []
  for (const child of zone.children ?? []) {
    if (child.visible === 0) continue
    if (child.menuType === 'dir') {
      const leaves = (child.children ?? []).filter(
        (c) => c.visible !== 0 && c.menuType === 'menu' && !!c.path,
      )
      if (leaves.length) groups.push({ key: `g-${child.id}`, title: menuTitle(child), items: leaves })
    } else if (child.menuType === 'menu' && child.path) {
      groups.push({ key: `i-${child.id}`, title: '', items: [child] })
    }
  }
  return groups
}

const blocks = computed(() => {
  const all = [...zones.value, ...(systemZone.value ? [systemZone.value] : [])]
  return all.map((zone) => ({ zone, groups: groupsOf(zone) })).filter((b) => b.groups.length > 0)
})

function go(node: MenuNode) {
  if (!node.path) return
  void router.push(node.path)
}
</script>

<template>
  <WidgetShell :title="t('workbench.widget.navAtlas')">
    <div class="atlas">
      <section v-for="block in blocks" :key="block.zone.id" class="atlas-zone">
        <header class="atlas-zone-head">
          <span class="atlas-zone-name">{{ menuTitle(block.zone) }}</span>
          <span class="atlas-zone-count">{{ countZoneItems(block.zone) }}</span>
        </header>

        <div class="atlas-zone-body">
          <template v-for="group in block.groups" :key="group.key">
            <span v-if="group.title" class="atlas-group-title">{{ group.title }}</span>
            <button
              v-for="item in group.items"
              :key="item.id"
              type="button"
              class="atlas-link"
              @click="go(item)"
            >
              {{ menuTitle(item) }}
            </button>
          </template>
        </div>
      </section>
    </div>
  </WidgetShell>
</template>

<style scoped>
.atlas {
  /* 每个大分类独占一行，行内「<小分类> 导航1 导航2…」横向自然换行 */
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.atlas-zone {
  display: flex;
  align-items: flex-start;
  gap: var(--bs-space-2);
  padding: 3px 4px;
  border-bottom: 1px dashed var(--bs-color-border-subtle);
}

.atlas-zone:last-child {
  border-bottom: none;
}

.atlas-zone-head {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: baseline;
  gap: 3px;
  min-width: 96px;
  padding: 1px 6px;
  border-radius: var(--bs-radius-sm);
  background: var(--bs-color-fill-light);
  white-space: nowrap;
}

.atlas-zone-name {
  font-size: var(--bs-typography-font-size-sm);
  font-weight: 700;
  color: var(--bs-color-fg-default);
}

.atlas-zone-name::before {
  content: "[";
  color: var(--bs-color-fg-muted);
}

.atlas-zone-name::after {
  content: "]";
  color: var(--bs-color-fg-muted);
}

.atlas-zone-count {
  font-size: 10px;
  color: var(--bs-color-fg-muted);
}

.atlas-zone-body {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0 1px;
  line-height: 1.75;
}

.atlas-group-title {
  flex: 0 0 auto;
  margin: 0 2px 0 6px;
  padding: 0 2px;
  font-size: var(--bs-typography-font-size-xs);
  font-weight: 600;
  color: var(--bs-color-fg-secondary);
  white-space: nowrap;
}

.atlas-group-title::before {
  content: "<";
}

.atlas-group-title::after {
  content: ">";
}

.atlas-zone-body > .atlas-group-title:first-child {
  margin-left: 0;
}

.atlas-link {
  flex: 0 0 auto;
  padding: 1px 4px;
  border: none;
  border-radius: var(--bs-radius-sm);
  background: transparent;
  color: var(--bs-color-fg-default);
  font-size: var(--bs-typography-font-size-xs);
  line-height: 1.6;
  white-space: nowrap;
  cursor: pointer;
}

.atlas-link:hover {
  background: var(--bs-color-fill-hover);
  color: var(--bs-color-primary);
}
</style>
