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

        <div v-for="group in block.groups" :key="group.key" class="atlas-group">
          <div v-if="group.title" class="atlas-group-title">{{ group.title }}</div>
          <div class="atlas-links">
            <button
              v-for="item in group.items"
              :key="item.id"
              type="button"
              class="atlas-link"
              @click="go(item)"
            >
              {{ menuTitle(item) }}
            </button>
          </div>
        </div>
      </section>
    </div>
  </WidgetShell>
</template>

<style scoped>
.atlas {
  column-count: 3;
  column-gap: var(--bs-space-4);
}

@media (max-width: 1400px) {
  .atlas {
    column-count: 2;
  }
}

@media (max-width: 767px) {
  .atlas {
    column-count: 1;
  }
}

.atlas-zone {
  break-inside: avoid;
  margin-bottom: var(--bs-space-3);
}

.atlas-zone-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
  padding: var(--bs-space-1) var(--bs-space-2);
  margin-bottom: var(--bs-space-1);
  border-radius: var(--bs-radius-sm);
  background: var(--bs-color-fill-light);
}

.atlas-zone-name {
  font-size: var(--bs-typography-font-size-sm);
  font-weight: 700;
  color: var(--bs-color-fg-default);
}

.atlas-zone-count {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.atlas-group + .atlas-group {
  margin-top: var(--bs-space-1);
}

.atlas-group-title {
  padding: 2px var(--bs-space-2);
  font-size: var(--bs-typography-font-size-xs);
  font-weight: 600;
  color: var(--bs-color-fg-secondary);
}

.atlas-links {
  display: flex;
  flex-wrap: wrap;
  gap: 2px var(--bs-space-1);
  padding: 0 var(--bs-space-1);
}

.atlas-link {
  padding: 2px var(--bs-space-2);
  border: none;
  border-radius: var(--bs-radius-sm);
  background: transparent;
  color: var(--bs-color-fg-default);
  font-size: var(--bs-typography-font-size-sm);
  cursor: pointer;
  text-align: left;
}

.atlas-link:hover {
  background: var(--bs-color-fill-hover);
  color: var(--bs-color-primary);
}
</style>
